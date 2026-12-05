use axum::{routing::{get, post}, Json, Router};
use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use tower_http::cors::CorsLayer;

#[derive(Deserialize, Clone, Debug)]
pub struct Region {
    pub id: String, pub demand_mw: f64, pub generation_mw: f64,
    pub reserve_pct: f64, pub storage_mwh: f64, pub max_discharge_mw: f64,
    pub priority: i32, pub cost_per_mw: f64,
}
#[derive(Deserialize, Clone, Debug)]
pub struct Link { pub from: String, pub to: String, pub capacity_mw: f64, pub loss_pct: f64 }
#[derive(Deserialize, Clone, Debug)]
pub struct Input { pub regions: Vec<Region>, pub links: Vec<Link>, pub strategy: String, pub step_hours: Option<f64> }

#[derive(Serialize, Clone, Debug, Default)]
pub struct RegionResult {
    pub id: String, pub demand_mw: f64, pub local_gen_mw: f64, pub storage_mw: f64,
    pub imported_mw: f64, pub allocated_mw: f64, pub unmet_mw: f64,
}
#[derive(Serialize, Debug)]
pub struct Output {
    pub strategy: String, pub regions: Vec<RegionResult>, pub flows: Vec<(String, String, f64)>,
    pub total_demand_mw: f64, pub total_allocated_mw: f64, pub unmet_mw: f64,
    pub cost: f64, pub explanation: String,
}

fn clamp0(x: f64) -> f64 { if x.is_finite() && x > 0.0 { x } else { 0.0 } }

struct State { res: Vec<RegionResult>, surplus: Vec<f64>, link_used: Vec<f64>, flows: Vec<(String, String, f64)>, cost: f64 }

fn serve(inp: &Input, idx: &HashMap<&str, usize>, st: &mut State, i: usize, share: f64) {
    let mut need = (st.res[i].demand_mw - st.res[i].local_gen_mw - st.res[i].storage_mw - st.res[i].imported_mw) * share;
    let mut cand: Vec<usize> = (0..inp.links.len()).filter(|&l| idx.get(inp.links[l].to.as_str()) == Some(&i)).collect();
    if inp.strategy == "COST_OPTIMIZED" {
        cand.sort_by(|&a, &b| {
            let ca = idx.get(inp.links[a].from.as_str()).map(|&s| inp.regions[s].cost_per_mw).unwrap_or(f64::MAX);
            let cb = idx.get(inp.links[b].from.as_str()).map(|&s| inp.regions[s].cost_per_mw).unwrap_or(f64::MAX);
            ca.partial_cmp(&cb).unwrap_or(std::cmp::Ordering::Equal)
        });
    }
    for l in cand {
        if need <= 1e-9 { break; }
        let lk = &inp.links[l];
        let Some(&s) = idx.get(lk.from.as_str()) else { continue };
        let eff = 1.0 - lk.loss_pct.clamp(0.0, 100.0) / 100.0;
        if eff <= 0.0 { continue; }
        let room = (clamp0(lk.capacity_mw) - st.link_used[l]).max(0.0);
        let send = room.min(st.surplus[s]).min(need / eff);
        if send <= 1e-9 { continue; }
        st.surplus[s] -= send; st.link_used[l] += send; need -= send * eff;
        st.res[i].imported_mw += send * eff;
        st.cost += send * inp.regions[s].cost_per_mw;
        st.flows.push((lk.from.clone(), lk.to.clone(), send));
    }
}

pub fn allocate(inp: &Input) -> Output {
    let step = inp.step_hours.unwrap_or(1.0).max(0.01);
    let n = inp.regions.len();
    let mut st = State {
        res: inp.regions.iter().map(|r| RegionResult { id: r.id.clone(), demand_mw: clamp0(r.demand_mw), ..Default::default() }).collect(),
        surplus: vec![0.0; n], link_used: vec![0.0; inp.links.len()], flows: vec![], cost: 0.0,
    };
    for (i, r) in inp.regions.iter().enumerate() {
        let gen = clamp0(r.generation_mw);
        let usable = gen - gen * (r.reserve_pct.clamp(0.0, 100.0) / 100.0);
        let used = usable.min(st.res[i].demand_mw);
        st.res[i].local_gen_mw = used; st.surplus[i] = usable - used;
    }
    for (i, r) in inp.regions.iter().enumerate() {
        let need = st.res[i].demand_mw - st.res[i].local_gen_mw;
        let cap = clamp0(r.max_discharge_mw).min(clamp0(r.storage_mwh) / step);
        st.res[i].storage_mw = need.min(cap).max(0.0);
    }
    let idx: HashMap<&str, usize> = inp.regions.iter().enumerate().map(|(i, r)| (r.id.as_str(), i)).collect();
    let mut order: Vec<usize> = (0..n).collect();
    match inp.strategy.as_str() {
        "PRIORITY" => order.sort_by(|&a, &b| inp.regions[b].priority.cmp(&inp.regions[a].priority)),
        "COST_OPTIMIZED" => order.sort_by(|&a, &b| inp.regions[a].cost_per_mw.partial_cmp(&inp.regions[b].cost_per_mw).unwrap_or(std::cmp::Ordering::Equal)),
        _ => {}
    }
    if inp.strategy == "PROPORTIONAL" {
        for share in [0.5, 1.0] { for i in 0..n { serve(inp, &idx, &mut st, i, share); } }
    } else {
        for &i in &order { serve(inp, &idx, &mut st, i, 1.0); }
    }
    let (mut td, mut ta, mut um) = (0.0, 0.0, 0.0);
    for r in st.res.iter_mut() {
        r.allocated_mw = (r.local_gen_mw + r.storage_mw + r.imported_mw).min(r.demand_mw);
        r.unmet_mw = (r.demand_mw - r.allocated_mw).max(0.0);
        td += r.demand_mw; ta += r.allocated_mw; um += r.unmet_mw;
    }
    let worst = st.res.iter().max_by(|a, b| a.unmet_mw.partial_cmp(&b.unmet_mw).unwrap_or(std::cmp::Ordering::Equal)).map(|r| (r.id.clone(), r.unmet_mw));
    let tail = match worst {
        Some((id, u)) if u > 1e-9 => format!("Largest shortfall: {} ({:.1} MW unmet).", id, u),
        _ => "No unmet demand.".to_string(),
    };
    let explanation = format!(
        "{}: served {:.1} of {:.1} MW ({:.1}% coverage). Local generation first (after reserve), then storage (power/energy limited), then imports over capacity-limited lossy links. {}",
        inp.strategy, ta, td, if td > 0.0 { ta / td * 100.0 } else { 100.0 }, tail);
    Output { strategy: inp.strategy.clone(), regions: st.res, flows: st.flows, total_demand_mw: td, total_allocated_mw: ta, unmet_mw: um, cost: st.cost, explanation }
}

async fn run(Json(inp): Json<Input>) -> Json<Output> { Json(allocate(&inp)) }

#[derive(Deserialize)]
struct CmpIn { regions: Vec<Region>, links: Vec<Link>, step_hours: Option<f64> }

async fn compare(Json(c): Json<CmpIn>) -> Json<Vec<Output>> {
    Json(["PROPORTIONAL", "PRIORITY", "COST_OPTIMIZED"].iter().map(|s| allocate(&Input {
        regions: c.regions.clone(), links: c.links.clone(), strategy: s.to_string(), step_hours: c.step_hours })).collect())
}

#[tokio::main]
async fn main() {
    let app = Router::new()
        .route("/health", get(|| async { "ok" }))
        .route("/api/optimize", post(run))
        .route("/api/optimize/compare", post(compare))
        .layer(CorsLayer::permissive());
    println!("Rust optimizer running on 127.0.0.1:8181");
    let l = tokio::net::TcpListener::bind("127.0.0.1:8181").await.unwrap();
    axum::serve(l, app).await.unwrap();
}

#[cfg(test)]
mod tests {
    use super::*;
    fn reg(id: &str, d: f64, g: f64, st: f64, pr: i32, c: f64) -> Region {
        Region { id: id.into(), demand_mw: d, generation_mw: g, reserve_pct: 10.0, storage_mwh: st, max_discharge_mw: 10.0, priority: pr, cost_per_mw: c }
    }
    fn scenario(strategy: &str) -> Input {
        Input {
            regions: vec![reg("A", 50.0, 20.0, 5.0, 1, 5.0), reg("B", 20.0, 100.0, 0.0, 2, 2.0), reg("C", 40.0, 0.0, 0.0, 3, 9.0)],
            links: vec![
                Link { from: "B".into(), to: "A".into(), capacity_mw: 15.0, loss_pct: 2.0 },
                Link { from: "B".into(), to: "C".into(), capacity_mw: 30.0, loss_pct: 2.0 }],
            strategy: strategy.into(), step_hours: Some(1.0),
        }
    }
    #[test]
    fn no_negative_allocations_and_demand_cap() {
        for s in ["PROPORTIONAL", "PRIORITY", "COST_OPTIMIZED"] {
            let o = allocate(&scenario(s));
            for r in &o.regions {
                assert!(r.allocated_mw >= 0.0 && r.unmet_mw >= 0.0 && r.imported_mw >= 0.0 && r.storage_mw >= 0.0);
                assert!(r.allocated_mw <= r.demand_mw + 1e-9);
            }
        }
    }
    #[test]
    fn respects_link_capacity() {
        for s in ["PROPORTIONAL", "PRIORITY", "COST_OPTIMIZED"] {
            let inp = scenario(s);
            let o = allocate(&inp);
            for l in &inp.links {
                let sent: f64 = o.flows.iter().filter(|f| f.0 == l.from && f.1 == l.to).map(|f| f.2).sum();
                assert!(sent <= l.capacity_mw + 1e-9, "{} exceeded link {}->{}", s, l.from, l.to);
            }
        }
    }
    #[test]
    fn respects_storage_limits() {
        let mut inp = scenario("PRIORITY");
        inp.regions[0].storage_mwh = 3.0;
        assert!(allocate(&inp).regions[0].storage_mw <= 3.0 + 1e-9);
        let mut inp2 = scenario("PRIORITY");
        inp2.regions[0].max_discharge_mw = 1.0;
        assert!(allocate(&inp2).regions[0].storage_mw <= 1.0 + 1e-9);
    }
    #[test]
    fn respects_reserve() {
        let o = allocate(&scenario("PRIORITY"));
        let b_sent: f64 = o.flows.iter().filter(|f| f.0 == "B").map(|f| f.2).sum();
        assert!(b_sent <= 70.0 + 1e-9);
    }
    #[test]
    fn identifies_unmet_demand() {
        let mut inp = scenario("PROPORTIONAL");
        inp.links.clear();
        let o = allocate(&inp);
        assert!(o.unmet_mw > 0.0 && o.explanation.contains("shortfall"));
    }
    #[test]
    fn total_allocated_not_exceeding_supply() {
        let o = allocate(&scenario("COST_OPTIMIZED"));
        assert!(o.total_allocated_mw <= 20.0 + 100.0 + 5.0 + 1e-9);
    }
}
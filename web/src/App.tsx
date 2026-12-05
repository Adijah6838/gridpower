import { useEffect, useState } from 'react';
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer } from 'recharts';
import { Activity, Zap, Battery, AlertTriangle } from 'lucide-react';

const API = 'http://localhost:8101/api';

export default function App() {
  const [balance, setBalance] = useState<any[]>([]);
  const [forecasts, setForecasts] = useState<any[]>([]);
  const [allocations, setAllocations] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    Promise.all([
      fetch(`${API}/analytics/regional-balance`).then(r => r.ok ? r.json() : Promise.reject(r.statusText)),
      fetch(`${API}/forecasts`).then(r => r.ok ? r.json() : Promise.reject(r.statusText)),
      fetch(`${API}/allocation-runs`).then(r => r.ok ? r.json() : Promise.reject(r.statusText))
    ])
    .then(([b, f, a]) => {
      setBalance(b);
      setForecasts(f);
      setAllocations(a);
      setLoading(false);
    })
    .catch(err => {
      console.error("Failed to fetch data:", err);
      setLoading(false);
    });
  }, []);

  const runAllocation = async () => {
    const res = await fetch(`${API}/allocation-runs`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ strategy: 'PROPORTIONAL' })
    });
    if (res.ok) {
      const data = await res.json();
      setAllocations(prev => [data, ...prev]);
      alert(`Allocation complete. Unmet demand: ${data.unmet_mw.toFixed(1)} MW`);
    }
  };

  if (loading) return <div className="min-h-screen bg-slate-900 text-white p-6">Loading data...</div>;

  return (
    <div className="min-h-screen bg-slate-900 text-slate-100 p-6 font-sans">
      <header className="flex justify-between items-center mb-6">
        <div>
          <h1 className="text-3xl font-bold text-emerald-400 flex items-center gap-2">
            <Zap /> GridPower
          </h1>
          <p className="text-slate-400">Smart Energy Distribution & Demand Forecasting</p>
        </div>
        <button onClick={runAllocation} className="bg-emerald-600 hover:bg-emerald-500 text-white px-4 py-2 rounded shadow flex items-center gap-2 transition">
          <Activity size={18} /> Run Allocation
        </button>
      </header>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-6">
        <div className="bg-slate-800 p-4 rounded-lg shadow border border-slate-700">
          <div className="flex items-center gap-2 text-slate-400 mb-2"><Zap size={18} /> Total Regions</div>
          <div className="text-3xl font-bold">{balance.length}</div>
        </div>
        <div className="bg-slate-800 p-4 rounded-lg shadow border border-slate-700">
          <div className="flex items-center gap-2 text-slate-400 mb-2"><Battery size={18} /> Total Generation (MWh)</div>
          <div className="text-3xl font-bold text-emerald-400">
            {balance.reduce((acc, r) => acc + (r.generation_mwh || 0), 0).toLocaleString(undefined, { maximumFractionDigits: 0 })}
          </div>
        </div>
        <div className="bg-slate-800 p-4 rounded-lg shadow border border-slate-700">
          <div className="flex items-center gap-2 text-slate-400 mb-2"><AlertTriangle size={18} /> Unmet Demand (Latest)</div>
          <div className="text-3xl font-bold text-amber-400">
            {allocations.length > 0 ? allocations[0].unmet_mw.toFixed(1) : 0} MW
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-slate-800 p-4 rounded-lg shadow border border-slate-700 h-96">
          <h2 className="text-lg font-semibold mb-4 text-slate-200">Regional Balance</h2>
          {balance.length === 0 ? <p className="text-slate-400">No data available</p> :
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={balance} margin={{ top: 5, right: 20, bottom: 5, left: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
              <XAxis dataKey="region" stroke="#94a3b8" />
              <YAxis stroke="#94a3b8" />
              <Tooltip contentStyle={{ backgroundColor: '#1e293b', borderColor: '#334155' }} />
              <Legend />
              <Bar dataKey="generation_mwh" fill="#10b981" name="Generation" />
              <Bar dataKey="consumption_mwh" fill="#3b82f6" name="Consumption" />
            </BarChart>
          </ResponsiveContainer>}
        </div>

        <div className="bg-slate-800 p-4 rounded-lg shadow border border-slate-700 h-96">
          <h2 className="text-lg font-semibold mb-4 text-slate-200">Recent Forecasts</h2>
          <div className="overflow-auto h-[300px]">
            {forecasts.length === 0 ? <p className="text-slate-400">No forecasts available</p> :
            <table className="w-full text-left text-sm text-slate-300">
              <thead className="text-xs uppercase bg-slate-700 text-slate-400 sticky top-0">
                <tr>
                  <th className="px-4 py-2">Method</th>
                  <th className="px-4 py-2">Version</th>
                  <th className="px-4 py-2">MAE</th>
                  <th className="px-4 py-2">MAPE</th>
                </tr>
              </thead>
              <tbody>
                {forecasts.map(f => (
                  <tr key={f.id} className="border-b border-slate-700 hover:bg-slate-700/50">
                    <td className="px-4 py-2">{f.method}</td>
                    <td className="px-4 py-2">v{f.version}</td>
                    <td className="px-4 py-2">{f.mae ? f.mae.toFixed(2) : '-'}</td>
                    <td className="px-4 py-2">{f.mape ? f.mape.toFixed(1) + '%' : '-'}</td>
                  </tr>
                ))}
              </tbody>
            </table>}
          </div>
        </div>
      </div>
    </div>
  );
}
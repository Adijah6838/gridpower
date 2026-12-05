package main

import (
	"context"
	"encoding/json"
	"log"
	"net/http"
	"os"
	"sync"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
)

type Reading struct {
	EventUID   string    `json:"event_uid"`
	MeterID    string    `json:"meter_id"`
	RecordedAt time.Time `json:"recorded_at"`
	KWh        *float64  `json:"kwh"`
}

type Batch struct {
	Readings []Reading `json:"readings"`
}

type Resp struct {
	Received   int `json:"received"`
	Accepted   int `json:"accepted"`
	Duplicates int `json:"duplicates"`
	Rejected   int `json:"rejected"`
	Missing    int `json:"missing"`
}

var (
	pool *pgxpool.Pool
	mu   sync.Mutex
)

func handleBatch(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", 405)
		return
	}
	var b Batch
	if err := json.NewDecoder(r.Body).Decode(&b); err != nil {
		http.Error(w, err.Error(), 400)
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 15*time.Second)
	defer cancel()

	resp := Resp{Received: len(b.Readings)}
	mu.Lock()
	defer mu.Unlock()
	for _, x := range b.Readings {
		if x.KWh == nil {
			resp.Missing++
			continue
		}
		if *x.KWh < 0 {
			resp.Rejected++
			continue
		}
		var regionID string
		err := pool.QueryRow(ctx, "SELECT region_id::text FROM smart_meters WHERE id=$1", x.MeterID).Scan(&regionID)
		if err != nil {
			resp.Rejected++
			continue
		}
		tag, err := pool.Exec(ctx,
			`INSERT INTO consumption_readings(event_uid,meter_id,region_id,recorded_at,kwh)
			 VALUES($1,$2,$3,$4,$5) ON CONFLICT (meter_id,event_uid) DO NOTHING`,
			x.EventUID, x.MeterID, regionID, x.RecordedAt, *x.KWh)
		if err != nil {
			resp.Rejected++
			continue
		}
		if tag.RowsAffected() > 0 {
			resp.Accepted++
		} else {
			resp.Duplicates++
		}
	}
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(resp)
}

func main() {
	dsn := os.Getenv("DATABASE_URL")
	if dsn == "" {
		dsn = "postgres://gridpower:gridpower@localhost:55434/gridpower"
	}
	var err error
	pool, err = pgxpool.New(context.Background(), dsn)
	if err != nil {
		log.Fatal(err)
	}
	mux := http.NewServeMux()
	mux.HandleFunc("/health", func(w http.ResponseWriter, _ *http.Request) { w.Write([]byte("ok")) })
	mux.HandleFunc("/ingest/readings", handleBatch)
	log.Println("Go ingestion running on 127.0.0.1:8183")
	log.Fatal(http.ListenAndServe("127.0.0.1:8183", mux))
}
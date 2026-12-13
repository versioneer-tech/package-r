package catalog

import (
	"context"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func TestBundledHTTPFSReadsRemoteParquet(t *testing.T) {
	cache := filepath.Join(t.TempDir(), "DuckDB's cache")
	database, err := openDuckDB(cache)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = database.Close() }()
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	data := t.TempDir()
	parquet := filepath.Join(data, "catalog.parquet")
	if _, err := database.ExecContext(ctx, "COPY (SELECT 42 AS value) TO '"+strings.ReplaceAll(parquet, "'", "''")+"' (FORMAT PARQUET)"); err != nil {
		t.Fatal(err)
	}
	var requests atomic.Int64
	files := http.FileServer(http.Dir(data))
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requests.Add(1)
		files.ServeHTTP(w, r)
	}))
	defer server.Close()
	var value int
	if err := database.QueryRowContext(ctx, "SELECT value FROM read_parquet(?)", server.URL+"/catalog.parquet").Scan(&value); err != nil {
		t.Fatal(err)
	}
	if value != 42 || requests.Load() == 0 {
		t.Fatalf("remote catalog read returned %d after %d requests", value, requests.Load())
	}
}

func TestBundledHTTPFSRepairsInvalidCache(t *testing.T) {
	cache := t.TempDir()
	path, err := bundledHTTPFS(cache)
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(path, []byte("incomplete extension"), 0o600); err != nil {
		t.Fatal(err)
	}
	database, err := openDuckDB(cache)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = database.Close() }()
	var loaded bool
	if err := database.QueryRow("SELECT loaded FROM duckdb_extensions() WHERE extension_name = 'httpfs'").Scan(&loaded); err != nil {
		t.Fatal(err)
	}
	if !loaded {
		t.Fatal("httpfs was not loaded after cache repair")
	}
}

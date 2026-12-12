package http

import (
	"bytes"
	"compress/gzip"
	"net/http"
	"net/http/httptest"
	"testing"
	"testing/fstest"

	"github.com/versioneer-tech/package-r/settings"
)

func TestParquetWorkerContentSecurityPolicy(t *testing.T) {
	_, store, _ := newPresignTestStorage(t)
	var compressed bytes.Buffer
	writer := gzip.NewWriter(&compressed)
	if _, err := writer.Write([]byte("postMessage('ready')")); err != nil {
		t.Fatal(err)
	}
	if err := writer.Close(); err != nil {
		t.Fatal(err)
	}
	assets := fstest.MapFS{
		"assets/parquet.worker-test.js.gz": {Data: compressed.Bytes()},
		"assets/app-test.js.gz":            {Data: compressed.Bytes()},
		"assets/parquet.worker-test.json":  {Data: []byte("{}")},
	}
	handler, err := NewHandler(nil, nil, store, &settings.Server{}, assets, nil)
	if err != nil {
		t.Fatal(err)
	}
	for _, test := range []struct {
		path   string
		policy string
	}{
		{"/static/assets/parquet.worker-test.js", "default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; connect-src http: https:;"},
		{"/static/assets/app-test.js", "default-src 'self'; style-src 'unsafe-inline';"},
		{"/static/assets/parquet.worker-test.json", "default-src 'self'; style-src 'unsafe-inline';"},
		{"/health", "default-src 'self'; style-src 'unsafe-inline';"},
	} {
		t.Run(test.path, func(t *testing.T) {
			response := httptest.NewRecorder()
			handler.ServeHTTP(response, httptest.NewRequest(http.MethodGet, test.path, http.NoBody))
			if response.Code != http.StatusOK {
				t.Fatalf("status = %d, want 200", response.Code)
			}
			if got := response.Header().Values("Content-Security-Policy"); len(got) != 1 || got[0] != test.policy {
				t.Fatalf("Content-Security-Policy = %q, want %q", got, test.policy)
			}
			if test.path == "/static/assets/parquet.worker-test.js" {
				if got := response.Header().Get("Cache-Control"); got != "no-cache" {
					t.Fatalf("worker Cache-Control = %q, want no-cache", got)
				}
			}
		})
	}
}

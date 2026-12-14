package catalog

import (
	"context"
	"fmt"
	"sync"
	"testing"
)

func TestDuckDBConcurrentFirstUse(t *testing.T) {
	start := make(chan struct{})
	results := make(chan error, 24)
	var workers sync.WaitGroup
	for range cap(results) {
		workers.Go(func() {
			<-start
			conn, err := GetDuckDBConn(context.Background())
			if err != nil {
				results <- err
				return
			}
			defer func() { _ = conn.Close() }()
			var value int
			err = conn.QueryRowContext(context.Background(), "SELECT 42").Scan(&value)
			if err == nil && value != 42 {
				err = fmt.Errorf("unexpected query result: %d", value)
			}
			results <- err
		})
	}
	close(start)
	workers.Wait()
	close(results)
	for err := range results {
		if err != nil {
			t.Error(err)
		}
	}
}

func TestDuckDBRequestCancellationKeepsPoolUsable(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if conn, err := GetDuckDBConn(ctx); err == nil {
		_ = conn.Close()
		t.Fatal("expected cancellation")
	}
	conn, err := GetDuckDBConn(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if err := conn.Close(); err != nil {
		t.Fatal(err)
	}
}

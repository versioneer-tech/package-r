package catalog

import (
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"runtime"
)

//go:embed httpfs.json
var httpfsManifest []byte

//go:embed httpfs.duckdb_extension.gz
var httpfsArchive []byte

type httpfsSpec struct {
	SHA256          string `json:"sha256"`
	ExtensionSHA256 string `json:"extension_sha256"`
}

func bundledHTTPFS(directory string) (string, error) {
	var manifest struct {
		Platforms map[string]httpfsSpec `json:"platforms"`
	}
	if err := json.Unmarshal(httpfsManifest, &manifest); err != nil {
		return "", fmt.Errorf("read bundled DuckDB httpfs manifest: %w", err)
	}
	platform := runtime.GOOS + "-" + runtime.GOARCH
	spec, ok := manifest.Platforms[platform]
	if !ok || fmt.Sprintf("%x", sha256.Sum256(httpfsArchive)) != spec.SHA256 {
		return "", fmt.Errorf("DuckDB httpfs bundle does not match %s; run make prepare-httpfs before building", platform)
	}

	directory = filepath.Join(directory, spec.ExtensionSHA256)
	if err := os.MkdirAll(directory, 0o700); err != nil {
		return "", fmt.Errorf("create DuckDB httpfs cache directory: %w", err)
	}
	extensionPath := filepath.Join(directory, "httpfs.duckdb_extension")
	if httpfsFileMatches(extensionPath, spec.ExtensionSHA256) {
		return extensionPath, nil
	}
	reader, err := gzip.NewReader(bytes.NewReader(httpfsArchive))
	if err != nil {
		return "", fmt.Errorf("open bundled DuckDB httpfs archive: %w", err)
	}
	defer func() { _ = reader.Close() }()

	file, err := os.CreateTemp(directory, ".httpfs-*")
	if err != nil {
		return "", fmt.Errorf("create DuckDB httpfs cache file: %w", err)
	}
	defer func() { _ = os.Remove(file.Name()) }()
	hash := sha256.New()
	_, copyErr := io.Copy(io.MultiWriter(file, hash), reader)
	closeErr := file.Close()
	if copyErr != nil {
		return "", fmt.Errorf("extract bundled DuckDB httpfs: %w", copyErr)
	}
	if closeErr != nil {
		return "", fmt.Errorf("close DuckDB httpfs cache file: %w", closeErr)
	}
	if hex.EncodeToString(hash.Sum(nil)) != spec.ExtensionSHA256 {
		return "", fmt.Errorf("bundled DuckDB httpfs checksum does not match")
	}
	// Publish a complete file so concurrent processes cannot load a partial copy.
	if err := os.Rename(file.Name(), extensionPath); err != nil {
		return "", fmt.Errorf("publish DuckDB httpfs cache file: %w", err)
	}
	return extensionPath, nil
}

func httpfsFileMatches(path, expected string) bool {
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() {
		return false
	}
	file, err := os.Open(path)
	if err != nil {
		return false
	}
	defer func() { _ = file.Close() }()
	hash := sha256.New()
	_, err = io.Copy(hash, file)
	return err == nil && hex.EncodeToString(hash.Sum(nil)) == expected
}

package http

import (
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/spf13/afero"

	"github.com/versioneer-tech/package-r/diskcache"
	"github.com/versioneer-tech/package-r/rules"
	"github.com/versioneer-tech/package-r/settings"
)

func TestResourcePatchPreservesDestinationNames(t *testing.T) {
	for _, action := range []string{"copy", "rename"} {
		for _, name := range []string{"a+b.txt", "100%.txt", "literal%2Fname.txt", "with space.txt"} {
			t.Run(action+"/"+name, func(t *testing.T) {
				root, store, user := newPresignTestStorage(t)
				writePresignTestFile(t, root, "source.txt")
				user.Perm.Create, user.Perm.Rename = true, true
				if err := store.Users.Update(user, "Perm"); err != nil {
					t.Fatal(err)
				}
				token := newTestAuthToken(t, store, user)
				cache := diskcache.NewNoOp()
				handler := handle(resourcePatchHandler(cache), "/api/resources", store, &settings.Server{Root: root})
				query := url.Values{"action": {action}, "destination": {"/" + name}}
				request := httptest.NewRequest(http.MethodPatch,
					"http://localhost/api/resources/source.txt?"+query.Encode(), http.NoBody)
				request.Header.Set("X-Auth", token)
				response := httptest.NewRecorder()
				handler.ServeHTTP(response, request)
				if response.Code != http.StatusOK {
					t.Fatalf("%s failed: %d %s", action, response.Code, response.Body.String())
				}
				actual, err := os.ReadFile(filepath.Join(root, name))
				if err != nil || string(actual) != "data" {
					t.Fatalf("destination content: %q, %v", actual, err)
				}
			})
		}
	}
}

func TestResourcePatchChecksTheDecodedDestinationRule(t *testing.T) {
	root, store, user := newPresignTestStorage(t)
	writePresignTestFile(t, root, "source.txt")
	user.Perm.Create = true
	user.Rules = []rules.Rule{{Path: "/private+data", Allow: false}}
	if err := store.Users.Update(user, "Perm", "Rules"); err != nil {
		t.Fatal(err)
	}
	query := url.Values{"action": {"copy"}, "destination": {"/private+data/file.txt"}}
	request := httptest.NewRequest(http.MethodPatch,
		"http://localhost/api/resources/source.txt?"+query.Encode(), http.NoBody)
	request.Header.Set("X-Auth", newTestAuthToken(t, store, user))
	response := httptest.NewRecorder()
	handler := handle(resourcePatchHandler(nil), "/api/resources", store, &settings.Server{Root: root})
	handler.ServeHTTP(response, request)
	if response.Code != http.StatusForbidden {
		t.Fatalf("expected denied destination, got %d: %s", response.Code, strings.TrimSpace(response.Body.String()))
	}
}

func TestWriteFileReturnsCloseError(t *testing.T) {
	closeErr := errors.New("close upload")
	fileSystem := &closeErrorFS{
		Fs:  afero.NewMemMapFs(),
		err: closeErr,
	}

	_, err := writeFile(fileSystem, "/upload.txt", io.NopCloser(&zeroReader{}))
	if !errors.Is(err, closeErr) {
		t.Fatalf("expected close error, got %v", err)
	}
}

type closeErrorFS struct {
	afero.Fs
	err error
}

func (f *closeErrorFS) OpenFile(name string, flag int, perm os.FileMode) (afero.File, error) {
	file, err := f.Fs.OpenFile(name, flag, perm)
	if err != nil {
		return nil, err
	}
	return &closeErrorFile{File: file, err: f.err}, nil
}

type closeErrorFile struct {
	afero.File
	err error
}

func (f *closeErrorFile) Close() error {
	return errors.Join(f.File.Close(), f.err)
}

type zeroReader struct{}

func (*zeroReader) Read([]byte) (int, error) {
	return 0, io.EOF
}

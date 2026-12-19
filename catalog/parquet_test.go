package catalog

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"path/filepath"
	"reflect"
	"strings"
	"testing"

	"github.com/versioneer-tech/package-r/share"
)

func TestParquetCatalogPreservesItemsAndLinks(t *testing.T) {
	geometries := []string{
		`{"type":"LineString","coordinates":[[16,48],[17,49]]}`,
		`{"type":"MultiPolygon","coordinates":[[[[16,48],[17,48],[17,49],[16,48]]]]}`,
		`{"type":"Point","coordinates":[0,0]}`,
		`{"type":"GeometryCollection","geometries":[{"type":"Point","coordinates":[16,48]}]}`,
	}
	rows := make([]catalogTestRow, len(geometries))
	for index, geometry := range geometries {
		href := "shared/data%23%3F%25%20name.tif"
		if index == 3 {
			href = "https://external.example/data.tif"
		}
		rows[index] = catalogTestRow{id: fmt.Sprintf("item %d", index), geometry: geometry, href: href}
		if index == 2 {
			rows[index].bbox = []float64{0, 0, 0, 0}
		}
	}
	options := &QueryOptions{
		CatalogURL:      writeCatalogTestParquet(t, rows),
		AssetsURL:       "https://package.example/api/public/share/test-share",
		CatalogEndpoint: "https://package.example/api/public/catalog/test-share",
		CollectionID:    "test-share",
		SharePath:       "/",
	}
	result, err := QueryCatalogParquet(context.Background(), options)
	if err != nil {
		t.Fatal(err)
	}
	items := collectionItems(result)
	if len(items) != len(rows) {
		t.Fatalf("expected %d Items, got %d", len(rows), len(items))
	}
	for index, feature := range items {
		link := itemLinks(feature)[0]
		parsed, parseErr := url.Parse(link["href"].(string))
		if parseErr != nil {
			t.Fatal(parseErr)
		}
		options.ItemID = strings.TrimPrefix(parsed.Path, "/api/public/catalog/test-share/items/")
		item, queryErr := QueryCatalogParquet(context.Background(), options)
		if queryErr != nil {
			t.Fatal(queryErr)
		}
		if item["type"] != "Feature" || item["id"] != rows[index].id {
			t.Fatalf("Item link returned the wrong row: %#v", item)
		}
		var geometry interface{}
		if geometryErr := json.Unmarshal([]byte(geometries[index]), &geometry); geometryErr != nil {
			t.Fatal(geometryErr)
		}
		if !reflect.DeepEqual(item["geometry"], geometry) {
			t.Fatalf("geometry changed: got %#v, want %#v", item["geometry"], geometry)
		}
		properties := item["properties"].(map[string]interface{})
		if datetime, present := properties["datetime"]; !present || datetime != nil {
			t.Fatalf("range Item must contain datetime: null: %#v", properties)
		}
		if index == 0 {
			href := item["assets"].(map[string]interface{})["data"].(map[string]interface{})["href"].(string)
			parsed, assetErr := url.Parse(href)
			if assetErr != nil || parsed.Path != "/api/public/share/test-share/shared/data#?% name.tif" || parsed.Fragment != "" || len(parsed.Query()) != 2 {
				t.Fatalf("asset URL changed the object path: %q, error %v", href, assetErr)
			}
		}
	}
	options.ItemID = ""
	options.RequestPath = "shared/"
	options.STAC = &share.STACMetadata{HTTPAuth: &share.STACHTTPAuth{STACAuth: share.STACAuth{
		IssuerURL: "https://identity.example", Audience: "test-share",
	}}}
	filtered, err := QueryCatalogParquet(context.Background(), options)
	if err != nil {
		t.Fatal(err)
	}
	if len(collectionItems(filtered)) != 3 || itemLinks(filtered)[0]["href"] != options.CatalogEndpoint+"/shared/" {
		t.Fatalf("incorrect filtered catalog: %#v", filtered)
	}
	if !reflect.DeepEqual(itemLinks(filtered)[0]["auth:refs"], []string{"oauth2-token"}) {
		t.Fatal("filtered self link lost its authentication reference")
	}
	options.RequestPath = ""
	options.ItemID = "missing"
	if _, err := QueryCatalogParquet(context.Background(), options); !errors.Is(err, ErrItemNotFound) {
		t.Fatalf("expected missing Item, got %v", err)
	}
}

func TestParquetCatalogRejectsDuplicateIDs(t *testing.T) {
	filename := writeCatalogTestParquet(t, []catalogTestRow{
		{id: "same", href: "one.tif"}, {id: "same", href: "two.tif"},
	})
	if _, err := QueryCatalogParquet(context.Background(), &QueryOptions{CatalogURL: filename}); err == nil {
		t.Fatal("duplicate Item ids must fail")
	}
}

func TestParquetCatalogRendersOnlyTheRequestedPage(t *testing.T) {
	options := &QueryOptions{
		CatalogURL: writeCatalogTestParquet(t, []catalogTestRow{
			{id: "z", href: "outside-page.tif", invalidTime: true},
			{id: "a", href: "first-page.tif"},
		}),
		CatalogEndpoint: "https://package.example/catalog/share",
		CollectionID:    "share",
		View:            Items,
		Limit:           1,
	}
	page, err := QueryCatalogParquet(context.Background(), options)
	if err != nil {
		t.Fatal(err)
	}
	items := collectionItems(page)
	if len(items) != 1 || items[0]["id"] != "a" || page["numberMatched"] != int64(2) {
		t.Fatalf("expected the first Item of two matches, got %#v", page)
	}
}

func TestParquetCatalogScopesItemsByCollection(t *testing.T) {
	options := &QueryOptions{
		CatalogURL: writeCatalogTestParquet(t, []catalogTestRow{
			{id: "shared", collection: "public", href: "public.tif"},
			{id: "shared", collection: "enhanced", href: "enhanced.tif"},
			{id: "unique", href: "unassigned.tif"},
		}),
		CatalogEndpoint: "https://package.example/api/public/catalog/share",
		CollectionID:    "share",
		View:            Root,
	}
	ctx := context.Background()
	root, err := QueryCatalogParquet(ctx, options)
	if err != nil {
		t.Fatal(err)
	}
	if root["type"] != "Catalog" || len(itemLinks(root)) != 6 {
		t.Fatalf("expected data link and three child Collections: %#v", root)
	}

	options.ItemID = "shared"
	if _, queryErr := QueryCatalogParquet(ctx, options); !errors.Is(queryErr, ErrAmbiguousItem) {
		t.Fatalf("expected an ambiguous Item ID, got %v", queryErr)
	}
	options.CollectionFilter = "public"
	item, err := QueryCatalogParquet(ctx, options)
	if err != nil {
		t.Fatal(err)
	}
	if item["id"] != "shared" || item["collection"] != "public" ||
		itemLinks(item)[0]["href"] != options.CatalogEndpoint+"/collections/public/items/shared" {
		t.Fatalf("unexpected scoped Item: %#v", item)
	}
	options.CollectionFilter, options.ItemID = "share", "unique"
	item, err = QueryCatalogParquet(ctx, options)
	if err != nil || item["collection"] != "share" {
		t.Fatalf("unexpected Item in the fallback Collection: %#v, %v", item, err)
	}
}

type catalogTestRow struct {
	id          string
	collection  string
	geometry    string
	href        string
	bbox        []float64
	invalidTime bool
}

func writeCatalogTestParquet(t *testing.T, rows []catalogTestRow) string {
	t.Helper()
	ctx := context.Background()
	conn, err := GetDuckDBConn(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = conn.Close() }()
	if _, err := conn.ExecContext(ctx, `CREATE OR REPLACE TEMP TABLE test_catalog (
		id VARCHAR, collection VARCHAR, geometry VARCHAR, bbox DOUBLE[], assets VARCHAR,
		start_datetime VARCHAR, end_datetime VARCHAR
	)`); err != nil {
		t.Fatal(err)
	}
	for _, row := range rows {
		if row.bbox == nil {
			row.bbox = []float64{16, 48, 17, 49}
		}
		assets, err := json.Marshal(map[string]interface{}{"data": map[string]interface{}{"href": row.href}})
		if err != nil {
			t.Fatal(err)
		}
		if _, err := conn.ExecContext(ctx, `INSERT INTO test_catalog VALUES
			(?, NULLIF(?, ''), ?, [?, ?, ?, ?], ?, CASE WHEN ? THEN 'invalid' ELSE '2026-01-01T00:00:00Z' END, '2026-01-02T00:00:00Z')`,
			row.id, row.collection, row.geometry, row.bbox[0], row.bbox[1], row.bbox[2], row.bbox[3], string(assets), row.invalidTime); err != nil {
			t.Fatal(err)
		}
	}
	filename := filepath.Join(t.TempDir(), "catalog.parquet")
	if _, err := conn.ExecContext(ctx, "COPY test_catalog TO '"+strings.ReplaceAll(filename, "'", "''")+"' (FORMAT PARQUET)"); err != nil {
		t.Fatal(err)
	}
	return filename
}

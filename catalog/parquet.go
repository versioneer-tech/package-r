package catalog

import (
	"context"
	"database/sql"
	"errors"
	"strings"
	"time"

	appLogging "github.com/versioneer-tech/package-r/logging"
)

const parquetRelation = ` FROM read_parquet(?, hive_partitioning = false)`
const parquetPositions = ` FROM read_parquet(?, hive_partitioning = false, file_row_number = true)`

var errInvalidItemID = errors.New("catalog Item id must be a nonempty string")

type parquetColumn struct {
	name, kind string
	children   []parquetColumn
}

func (c parquetColumn) field(name string) parquetColumn {
	for _, child := range c.children {
		if child.name == name {
			return child
		}
	}
	return parquetColumn{}
}

func readParquetColumn(rows *sql.Rows) (parquetColumn, error) {
	var column parquetColumn
	if !rows.Next() {
		return column, errors.New("incomplete Parquet schema")
	}
	var numChildren sql.NullInt64
	var kind sql.NullString
	if err := rows.Scan(&column.name, &numChildren, &kind); err != nil {
		return column, err
	}
	column.kind = kind.String
	for range numChildren.Int64 {
		child, err := readParquetColumn(rows)
		if err != nil {
			return column, err
		}
		column.children = append(column.children, child)
	}
	return column, nil
}

func quoteColumn(name string) string {
	return `"` + strings.ReplaceAll(name, `"`, `""`) + `"`
}

func eligibleAssets(assets parquetColumn) string {
	if assets.kind == "VARCHAR" || assets.kind == "JSON" {
		return `len(list_filter(json_extract(TRY_CAST("assets" AS JSON), '$.*.href'), lambda value: json_type(value) = 'VARCHAR')) > 0`
	}
	var hrefs []string
	if strings.HasPrefix(assets.kind, "STRUCT(") {
		for _, asset := range assets.children {
			if strings.HasPrefix(asset.kind, "STRUCT(") && asset.field("href").kind == "VARCHAR" {
				hrefs = append(hrefs, `("assets".`+quoteColumn(asset.name)+`)."href" IS NOT NULL`)
			}
		}
	}
	if len(hrefs) == 0 {
		return "false"
	}
	return "(" + strings.Join(hrefs, " OR ") + ")"
}

type parquetCatalog struct {
	conn           *sql.Conn
	url            string
	schema         parquetColumn
	eligible       string
	collectionExpr string
	itemIDExpr     string
}

func openParquetCatalog(ctx context.Context, conn *sql.Conn, catalogURL string) (p parquetCatalog, err error) {
	p = parquetCatalog{conn: conn, url: catalogURL, collectionExpr: "''", itemIDExpr: "NULL::VARCHAR"}
	rows, err := p.query(ctx, `SELECT name, num_children, duckdb_type FROM parquet_schema(?)`)
	if err != nil {
		return p, err
	}
	defer func() { err = errors.Join(err, rows.Close()) }()
	p.schema, err = readParquetColumn(rows)
	if err != nil {
		return p, err
	}
	if p.schema.field("collection").kind == "VARCHAR" {
		p.collectionExpr = `coalesce("collection", '')`
	}
	if p.schema.field("id").kind == "VARCHAR" {
		p.itemIDExpr = `"id"`
	}
	p.eligible = eligibleAssets(p.schema.field("assets"))
	return p, rows.Err()
}

func (p *parquetCatalog) query(ctx context.Context, query string, args ...any) (*sql.Rows, error) {
	return p.conn.QueryContext(ctx, query, append([]any{p.url}, args...)...)
}

func (p *parquetCatalog) projected(fields ...string) string {
	var selected []string
	for _, field := range fields {
		if p.schema.field(field).name != "" {
			selected = append(selected, quoteColumn(field))
		}
	}
	if len(selected) == 0 {
		return "NULL"
	}
	return strings.Join(selected, ", ")
}

// Item lookups only need the set of Collections to build links. If all rows
// declare the same Collection, the asset columns cannot change that set for
// an Item that exists. Catalog summaries and pages need exact eligible counts.
func (p *parquetCatalog) collections(ctx context.Context, withCounts bool) (ids map[string]bool, counts map[string]int64, err error) {
	if !withCounts {
		if p.collectionExpr == "''" {
			return map[string]bool{"": true}, nil, nil
		}
		ids, err = p.distinctCollections(ctx, `SELECT DISTINCT `+p.collectionExpr+parquetRelation+` LIMIT 2`)
		if err != nil || len(ids) <= 1 {
			return ids, nil, err
		}
		ids, err = p.distinctCollections(ctx, `SELECT DISTINCT `+p.collectionExpr+parquetRelation+` WHERE `+p.eligible)
		return ids, nil, err
	}
	return p.collectionCounts(ctx)
}

func (p *parquetCatalog) distinctCollections(ctx context.Context, query string) (ids map[string]bool, err error) {
	rows, err := p.query(ctx, query)
	if err != nil {
		return nil, err
	}
	defer func() { err = errors.Join(err, rows.Close()) }()
	ids = make(map[string]bool)
	for rows.Next() {
		var id string
		if err := rows.Scan(&id); err != nil {
			return nil, err
		}
		ids[id] = true
	}
	return ids, rows.Err()
}

func (p *parquetCatalog) collectionCounts(ctx context.Context) (ids map[string]bool, counts map[string]int64, err error) {
	query := `SELECT ` + p.collectionExpr + `, count(*), count(NULLIF(` + p.itemIDExpr + `,'')), count(DISTINCT ` + p.itemIDExpr + `)` +
		parquetRelation + ` WHERE ` + p.eligible + ` GROUP BY 1`
	rows, err := p.query(ctx, query)
	if err != nil {
		return nil, nil, err
	}
	defer func() { err = errors.Join(err, rows.Close()) }()
	ids = make(map[string]bool)
	counts = make(map[string]int64)
	for rows.Next() {
		var id string
		var count, validIDs, distinctIDs int64
		if err := rows.Scan(&id, &count, &validIDs, &distinctIDs); err != nil {
			return nil, nil, err
		}
		if count != validIDs {
			return nil, nil, errInvalidItemID
		}
		if count != distinctIDs {
			return nil, nil, errors.New("catalog Item IDs must be unique within each Collection")
		}
		ids[id] = true
		counts[id] = count
	}
	return ids, counts, rows.Err()
}

func scanCatalogRows(rows *sql.Rows, consume func(map[string]interface{}) error) (err error) {
	defer func() { err = errors.Join(err, rows.Close()) }()
	columns, err := rows.Columns()
	if err != nil {
		return err
	}
	values := make([]any, len(columns))
	pointers := make([]any, len(columns))
	for i := range values {
		pointers[i] = &values[i]
	}
	for rows.Next() {
		if err := rows.Scan(pointers...); err != nil {
			return err
		}
		entry := make(map[string]interface{}, len(columns))
		for i, column := range columns {
			value := values[i]
			if column != "id" && column != "collection" {
				value = tryParseJSON(value)
			}
			entry[column] = value
		}
		if err := consume(entry); err != nil {
			return err
		}
	}
	return rows.Err()
}

func (p *parquetCatalog) filter(predicate string, scoped bool, collection string) (where string, args []any) {
	where = " WHERE " + predicate
	if scoped {
		return where + " AND " + p.collectionExpr + " = ?", []any{collection}
	}
	return where, nil
}

func (p *parquetCatalog) summaries(ctx context.Context, publication *publication, collection string) error {
	fields := p.projected("collection", "stac_version", "bbox", "properties", "datetime", "start_datetime", "end_datetime", "created", "license", "links")
	where, args := p.filter(p.eligible, publication.options.CollectionFilter != "", collection)
	rows, err := p.query(ctx, "SELECT "+fields+parquetRelation+where, args...)
	if err != nil {
		return err
	}
	return scanCatalogRows(rows, func(entry map[string]interface{}) error {
		sourceID, _ := entry["collection"].(string)
		id := publication.collectionID(sourceID)
		if err := normalizeItemProperties(entry); err != nil {
			return err
		}
		summary := publication.collections[id]
		if summary == nil {
			summary = &collectionSummary{}
			publication.collections[id] = summary
		}
		summary.add(entry)
		return nil
	})
}

func (p *parquetCatalog) itemSelection(options *QueryOptions, relativePrefix, collection, predicate string) (where string, args []any) {
	where, args = p.filter(predicate, options.CollectionFilter != "", collection)
	if options.ItemID != "" {
		where += " AND " + p.itemIDExpr + " = ?"
		args = append(args, options.ItemID)
		if relativePrefix == "" {
			where += " LIMIT 2"
		}
	} else if options.View == Items {
		where += " ORDER BY " + p.itemIDExpr + " LIMIT ? OFFSET ?"
		args = append(args, options.Limit, options.Offset)
	}
	return where, args
}

func placeholders(count int) string {
	return strings.TrimSuffix(strings.Repeat("?,", count), ",")
}

// Select page positions before touching the payload columns. A deep OFFSET
// can put nearly the whole catalog in the sort buffer if the rows are wide.
func (p *parquetCatalog) positionedItems(ctx context.Context, options *QueryOptions, collection, selection string, args []any) (*sql.Rows, error) {
	positions, groups, err := p.selectPositions(ctx, options, collection, selection, args)
	if err != nil {
		return nil, err
	}
	if len(positions) == 0 {
		return nil, nil
	}
	query := `SELECT * EXCLUDE (file_row_number)` + parquetPositions +
		` WHERE file_row_group_number IN (` + placeholders(len(groups)) + `)` +
		` AND file_row_number IN (` + placeholders(len(positions)) + `) ORDER BY "id"`
	return p.query(ctx, query, append(groups, positions...)...)
}

func (p *parquetCatalog) selectPositions(ctx context.Context, options *QueryOptions, collection, selection string, args []any) (positions, groups []any, err error) {
	const fields = "SELECT file_row_number, file_row_group_number"
	if options.ItemID != "" {
		// A unique key can be located from the ID and Collection columns alone.
		// Check the selected row's assets when rendering it.
		narrow, narrowArgs := p.itemSelection(options, "", collection, "true")
		rows, queryErr := p.query(ctx, fields+parquetPositions+narrow, narrowArgs...)
		if queryErr != nil {
			return nil, nil, queryErr
		}
		positions, groups, err = readRowPositions(rows)
		if err != nil || len(positions) < 2 {
			return positions, groups, err
		}
		// If the ID occurs more than once, disambiguate among eligible rows.
	}
	rows, err := p.query(ctx, fields+parquetPositions+selection, args...)
	if err != nil {
		return nil, nil, err
	}
	return readRowPositions(rows)
}

func readRowPositions(rows *sql.Rows) (positions, groups []any, err error) {
	defer func() { err = errors.Join(err, rows.Close()) }()
	seenGroups := map[int64]bool{}
	for rows.Next() {
		var position, group int64
		if err := rows.Scan(&position, &group); err != nil {
			return nil, nil, err
		}
		positions = append(positions, position)
		if !seenGroups[group] {
			seenGroups[group] = true
			groups = append(groups, group)
		}
	}
	return positions, groups, rows.Err()
}

func (p *parquetCatalog) readItems(ctx context.Context, options *QueryOptions, relativePrefix, collection string) ([]catalogItem, error) {
	selection, args := p.itemSelection(options, relativePrefix, collection, p.eligible)
	var rows *sql.Rows
	var err error
	positionsAvailable := p.schema.field("file_row_number").name == "" && p.schema.field("file_row_group_number").name == ""
	if relativePrefix == "" && (options.View == Items || options.ItemID != "") && positionsAvailable {
		rows, err = p.positionedItems(ctx, options, collection, selection, args)
	} else {
		rows, err = p.query(ctx, "SELECT *"+parquetRelation+selection, args...)
	}
	if err != nil {
		return nil, err
	}
	if rows == nil {
		return nil, nil
	}
	var items []catalogItem
	err = scanCatalogRows(rows, func(entry map[string]interface{}) error {
		if !hasMatchingAsset(entry, options.SharePath, relativePrefix, options.AssetMappings) {
			return nil
		}
		id, ok := entry["id"].(string)
		if !ok || id == "" {
			return errInvalidItemID
		}
		collectionID, _ := entry["collection"].(string)
		if collectionID == "" {
			delete(entry, "collection")
		}
		if normalizeErr := normalizeCatalogItem(entry, options); normalizeErr != nil {
			return normalizeErr
		}
		items = append(items, catalogItem{id: id, collection: collectionID, entry: entry})
		return nil
	})
	return items, err
}

func (p *parquetCatalog) publish(ctx context.Context, options *QueryOptions) (map[string]interface{}, error) {
	metadata := options.ItemID == "" && options.View != AssetPath && options.View != Items
	paged := options.ItemID == "" && options.View == Items
	ids, counts, err := p.collections(ctx, metadata || paged)
	if err != nil {
		return nil, err
	}
	unassigned := ids[""]
	publication, err := newPublication(options, ids)
	if err != nil {
		return nil, err
	}
	collection := options.CollectionFilter
	if unassigned && collection == publication.fallbackID {
		collection = ""
	}
	return p.respond(ctx, publication, counts, collection, metadata, paged)
}

func (p *parquetCatalog) respond(ctx context.Context, publication *publication, counts map[string]int64, collection string, metadata, paged bool) (map[string]interface{}, error) {
	options := publication.options
	grouped := len(publication.ids) > 1
	if metadata {
		if options.View == Collections && !grouped {
			return nil, ErrCollectionNotFound
		}
		if options.View != Root || !grouped {
			if err := p.summaries(ctx, publication, collection); err != nil {
				return nil, err
			}
		}
		return publication.collectionResponse()
	}
	var matched int64
	if paged {
		if grouped && options.CollectionFilter == "" {
			return nil, ErrCollectionNotFound
		}
		if !grouped {
			for _, count := range counts {
				matched = count
			}
		} else {
			matched = counts[collection]
		}
		if int64(options.Offset) >= matched {
			return publication.itemResponse("", nil, matched)
		}
	}
	relativePrefix := relativeAssetPrefix(options.SharePath, options.RequestPath)
	items, err := p.readItems(ctx, options, relativePrefix, collection)
	if err != nil {
		return nil, err
	}
	return publication.itemResponse(relativePrefix, items, matched)
}

// QueryCatalogParquet reads the metadata or Items needed for one catalog response.
func QueryCatalogParquet(ctx context.Context, options *QueryOptions) (result map[string]interface{}, err error) {
	started := time.Now()
	defer func() {
		if err != nil {
			message := redactCatalogURL(err.Error(), options.CatalogURL)
			if message != err.Error() {
				err = errors.New(message)
			}
		}
		appLogging.Timedf(time.Since(started), "duckdb catalog-query duration=%s error=%v", time.Since(started), err)
	}()
	conn, err := GetDuckDBConn(ctx)
	if err != nil {
		return nil, err
	}
	defer func() { err = errors.Join(err, conn.Close()) }()
	p, err := openParquetCatalog(ctx, conn, options.CatalogURL)
	if err != nil {
		return nil, err
	}
	return p.publish(ctx, options)
}

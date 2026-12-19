# Compare Vienna’s field maps

[Fields of the World](https://source.coop/ftw/harmonized-field-data/at)
publishes agricultural parcel boundaries from several countries in a
common format. We clipped the Austrian data to Vienna and combined the
annual editions into one file so we can share individual records in
packageR and measure parcels in Python.

A vineyard in Döbling appears as one parcel on Vienna’s 2019 map and
four on the 2020 map. Did its outer boundary move?

[![The 2019 vineyard outline and the four 2020 parcel outlines occupy the same ground inside a dashed rectangle.](stac-browser.png)](stac-browser.png)

*Both panels use the same 2022 aerial photo. The dashed line marks
the 2019 bounding box. The solid lines follow the parcel boundaries
in GeoParquet. Datenquelle: Stadt Wien - data.wien.gv.at.*

All twelve maps from 2015 to 2026 fit in **one 15.7 MB GeoParquet file**.
Each row describes one parcel and how a grower declared its use that year.

## Get started

Run the Python examples from the root of your packageR checkout with
[uv](https://docs.astral.sh/uv/) installed. The checkout already contains
the catalog. The first run installs the locked Python dependencies.

### Count vineyard parcels in two years

```bash
uv run --locked --only-group test python - <<'PY'
import pyarrow.parquet as pq

for year in ["2019", "2020"]:
    rows = pq.read_table(
        "tests/data/vienna-parcels/catalog.parquet",
        columns=["crop:name"],
        filters=[("collection", "=", year)],
    )
    print(year, rows.column("crop:name").to_pylist().count("WEIN"))
PY
```

You should get 910 vineyard records for 2019 and 2,274 for 2020.
Try `WINTERWEICHWEIZEN` for common winter wheat. The file groups rows
by year, so the reader can skip other editions. You only need the crop
column for this count. To measure hectares, you need the parcel outlines.

Continue with the [browser walkthrough](#open-the-parcel-catalog-in-packager)
or [measure the vineyard](#check-the-shape-before-you-measure-it) in Python.
You can also [compare parcels with farms](#compare-farms-with-parcels) or
[try the greenhouse question with an analyst](#evaluate-an-answer-against-the-evidence).

## Open the parcel catalog in packageR

Follow the [local setup](https://github.com/versioneer-tech/package-r/blob/main/CONTRIBUTING.md#build-and-run)
to build packageR from the same checkout, start rclone S3 and create the
`admin` account. Rclone serves the `data` bucket from a local directory.
From the repository root, copy the catalog into that bucket.

```bash
mkdir -p local-s3/data/vienna-parcels
cp tests/data/vienna-parcels/catalog.parquet local-s3/data/vienna-parcels/
```

Add the share to the local database before starting packageR. If the
server is already running, stop it first.

```bash
./package-r --database=local-state/package-r.db \
  shares add admin vienna-parcels /vienna-parcels \
  --description="Vienna parcel declarations, 2015 to 2026, clipped to the city boundary" \
  --catalog-name=catalog.parquet
```

Start packageR with the command from the local setup. Sign in and open
**vienna-parcels** to see the file. The public catalog has one Collection
per year and one Item per parcel in that year.

![The packageR file list shows catalog.parquet in the vienna-parcels folder.](package-r-listing.png)

## Find the vineyard in STAC Browser

Allow `http://127.0.0.1:8080` as a
[browser origin](../../how-to-guides/configuration.md#catalogs) in packageR
and S3. For packageR, set `PACKAGE_R_CORS_ALLOWED_ORIGINS=http://127.0.0.1:8080`
in the terminal where you start the server. Restart it if it is already running.

In a separate terminal, download and start the
[STAC Browser Docker image](https://github.com/radiantearth/stac-browser/blob/v5.2.2/docs/docker.md#use-an-existing-image).
The image uses Linux AMD64. On Arm, use Docker with AMD64 emulation.

```bash
stac_browser_image=ghcr.io/radiantearth/stac-browser:5.2.2@sha256:c392a135d9590cc17cf65d72b30bb700b3e2fd9ec31bb5948e98ec32e575fa0d
docker pull --platform linux/amd64 "$stac_browser_image"
docker run --rm --platform linux/amd64 -p 127.0.0.1:8080:8080 \
  -e SB_catalogUrl=http://127.0.0.1:8888/api/public/catalog/vienna-parcels \
  "$stac_browser_image"
```

If the services run on a cloud VM, forward ports `8080`, `8888` and `19100`
to the same ports on your laptop to use the loopback URLs.

1. Open `http://127.0.0.1:8080` to load the Vienna catalog.
2. Open **2019**. The **Items** heading shows 3,723 parcels. Select an Item
   to see its location. Under **Metadata**, find **Crop** and **Name**.
3. To go straight to the vineyard, open this URL in your browser and look
   for `WEIN`. Keep the `.0` even if STAC Browser omits it from the heading.

   ```text
   http://127.0.0.1:8080/external/http://127.0.0.1:8888/api/public/catalog/vienna-parcels/collections/2019/items/4354875.0
   ```

Check the Collection before you use the date. In the
[STAC Browser Item screenshot](stac-item.png), the determination date is in
July 2018 and the Collection is **2019**. The same ID occurs in both editions.
Use the Collection and the Item ID together.

Open the Item URL as JSON. Compare the coordinates of `geometry` with
the four corners of `bbox`. For this Item, packageR returns the bounding
box as a polygon. STAC Browser draws it in blue. The GeoParquet file
stores the parcel outline as well-known binary (WKB). Both shapes pass
a polygon validity check. Only the outline measures the parcel.

Download **Vienna parcel dataset** once. All Items link to the same file.

To compare years, change the Collection and Item ID in the URL.

| Place | Edition | Item IDs |
| --- | --- | --- |
| Döbling | 2019 | `4354875.0` |
| Döbling | 2020 | `102449480.0`, `102449476.0`, `102449478.0`, `102449084.0` |
| Simmering | 2023 | `113140060.0` |

## Load the parcels in Python

From the repository root, start `uv run --locked --only-group test python`
and run the setup below. Then run any analysis block in the same session.
You can also save the setup and one analysis in a script and pass its path
after `python`.

The setup checks the checksum of the bundled catalog. To analyse a
[rebuilt catalog](#rebuild-the-vienna-subset), set `path` to that file.
Record the checksum it prints with your results.

```python
from functools import cache
from hashlib import sha256
from pathlib import Path

import geopandas as gpd

reference = Path("tests/data/vienna-parcels/catalog.parquet")
path = reference
checksum = sha256(path.read_bytes()).hexdigest()
print(f"SHA-256 {checksum}  {path}")
if path.resolve() == reference.resolve():
    expected = "113617618d6eb43ff1bdc5c06ed8bd2b12cfcab87e5f427cc98f0e38357cba37"
    assert checksum == expected, "Check the version of the bundled catalog"

source = gpd.read_parquet(
    path,
    columns=["collection", "id", "crop:name", "bbox", "geometry"],
).rename(columns={"collection": "year", "crop:name": "crop"})
source["year"] = source.year.astype(int)
years = range(2015, 2027)
assert source.crs.to_epsg() == 4326
assert set(source.year) == set(years)
assert not source.duplicated(["year", "id"]).any()
assert source.geometry.is_valid.all()
assert source.geometry.notna().all() and not source.geometry.is_empty.any()
fields = source.to_crs(3035)
counts = fields.groupby("year").size()

vines = "WEIN"
wheat = "WINTERWEICHWEIZEN"
greenhouse = "GEMÜSE IM GEWÄCHSHAUS"
tunnel = "GEMÜSE IM FOLIENTUNNEL"

def hectares(shape):
    return shape.area / 10_000

@cache
def footprint(year, crop=None):
    rows = fields[fields.year == year]
    if crop is not None:
        rows = rows[rows.crop == crop]
    return rows.geometry.union_all()
```

Use the year and ID together to identify a row. The file contains parcel
outlines clipped to Vienna. The original `ftw:source_area` can include
land outside the city. We measure the clipped outlines in the European
equal-area projection (EPSG:3035) and divide square metres by 10,000 to
get hectares. `footprint` merges overlaps and caches each result for use
in the same session.

## Check the shape before you measure it

After the [Python setup](#load-the-parcels-in-python), construct the
rectangle in longitude and latitude before you project it. Find the
2020 vineyards with a positive area inside the 2019 boundary.

```python
from shapely import box

key = (source.year == 2019) & (source.id == "4354875.0")
bounds = source.loc[key, "bbox"].item()
rectangle = gpd.GeoSeries([box(**bounds)], crs=source.crs).to_crs(fields.crs).item()
vineyard = fields.loc[key, "geometry"].item()

candidates = fields[(fields.year == 2020) & (fields.crop == vines)]
pieces = candidates[candidates.intersection(vineyard).area > 0]
merged = pieces.geometry.union_all()
difference = vineyard.symmetric_difference(merged).area
print(f"Box {hectares(rectangle):.2f} ha, vineyard {hectares(vineyard):.2f} ha")
print(pieces.id.tolist(), f"combined {hectares(merged):.2f} ha")
print(f"Area inside only one outline: {difference:.3f} m²")

assert round(hectares(rectangle), 2) == 13.87
assert round(hectares(vineyard), 2) == 6.54
assert len(pieces) == 4
assert difference < 1  # square metre
```

The rectangle covers **13.87 hectares**. The vineyard covers **6.54** in
both editions. Dividing by four takes the mean to 1.64 hectares per
record, down 75%. Equal totals alone could hide a shift to different
ground. The symmetric difference measures the land inside one outline
but outside the other. Here it covers about **0.041 square metres** and
measures agreement between the digital outlines.

Try a failure case with this file. Substitute `rectangle` for
`vineyard` in the vineyard area assertion. The rectangle is valid, but the
check fails because it covers 13.87 hectares. Keep the expected values
with the file checksum. If a new edition fails a check, review the
source and the calculation before you change the expected result.

## Count the records and the hectares

```python
import pandas as pd

area = pd.Series({year: hectares(footprint(year)) for year in years})
annual = pd.DataFrame({
    "records": counts,
    "mapped_ha": area,
    "ha_per_record": area / counts,
    "wheat_ha": [hectares(footprint(year, wheat)) for year in years],
    "vines_ha": [hectares(footprint(year, vines)) for year in years],
})
print(annual.round(3).to_string())
print((100 * (annual.loc[2026] / annual.loc[2015] - 1)).round(1))
```

If you started packageR, compare the Python counts with `numberMatched` on
each year’s [Item list](../../reference-guides/http-api.md#public-catalogs),
for example `/collections/2019/items`. The first page returns 100 Items
by default. All twelve totals matched in our check.

The file contains 57,570 annual records. Count each one once in its
edition, including small pieces along the boundary, meadows, fallow land
and hedges. Merge overlapping shapes before measuring each year. Summing
individual areas would count up to 3.2 hectares twice in a year.

Dividing mapped area by record count gives 1.32 hectares per record
in 2015 and 0.83 in 2026, down 37.1%. This ratio describes how the map
divides up the land. Parcel IDs cannot identify farms. Calculate changes
before rounding.

| Year | Records | Mapped area (ha) | Common winter wheat (ha) | Vines (ha) | At the Donaustadt point |
| --- | ---: | ---: | ---: | ---: | --- |
| 2015 | 3,797 | 5,009 | 1,177 | 503 | Winter wheat |
| 2016 | 3,813 | 4,994 | 1,209 | 512 | Sugar beet |
| 2017 | 3,767 | 4,967 | 1,120 | 518 | Winter wheat |
| 2018 | 3,759 | 4,921 | 1,168 | 521 | Winter rapeseed |
| 2019 | 3,723 | 4,885 | 1,014 | 525 | Winter wheat |
| 2020 | 5,143 | 4,945 | 962 | 587 | Winter wheat |
| 2021 | 4,972 | 4,873 | 821 | 582 | Winter rye |
| 2022 | 5,114 | 4,864 | 847 | 586 | Field vegetables for processing |
| 2023 | 5,935 | 4,884 | 810 | 590 | Grain maize |
| 2024 | 5,876 | 4,841 | 660 | 590 | Soybeans |
| 2025 | 5,854 | 4,826 | 730 | 586 | Field vegetables |
| 2026 | 5,817 | 4,825 | 700 | 588 | Winter wheat |

## Check the two largest increases in parcel counts

Use the original German labels. Each crop has its own merged area.
Different labels can overlap, so use the annual union for the city total.

```python
by_crop = fields.groupby(["year", "crop"])
crop_area = by_crop.geometry.apply(
    lambda shapes: hectares(shapes.union_all())
).unstack(fill_value=0)
crop_count = by_crop.size().unstack(fill_value=0)
crops = [wheat, vines, "WINTERGERSTE", "SOJABOHNEN", "WINTERROGGEN", "ZUCKERRÜBEN"]
print(crop_area[crops].round(1).to_string())
print(crop_area.idxmax(axis=1))
print(crop_count[vines], crop_count[[greenhouse, tunnel]].sum(axis=1))
print(sorted(fields.loc[fields.year == 2026, "crop"].unique()))
```

- In 2020 the count rose by 1,420. Vineyards accounted for 1,364 of the
  increase. The Vienna Chamber of Agriculture describes the
  [new register](https://wien.lko.at/media.php?filename=download%3D%2F2021.07.01%2F1625126310209992.pdf&rn=Jahrest%C3%A4tigkeitsbericht+2020.pdf#page=31)
  and [growers who previously made no application](https://wien.lko.at/media.php?filename=download%3D%2F2021.07.01%2F1625126310209992.pdf&rn=Jahrest%C3%A4tigkeitsbericht+2020.pdf#page=12).
- In 2023 the count rose by 821. Greenhouse and tunnel vegetable records
  rose by 451. [Agrarmarkt Austria’s guidance](https://www.ama.at/media/rrtghlfi/merkblatt_amb2023_v1.pdf#page=2)
  explains the new fee calculation and the reporting thresholds.

The last line lists all 2026 labels. For example, look for `ERDBEEREN`
(strawberries), `SONNENBLUMEN` (sunflowers) and `ÖLKÜRBISSE` (oil
pumpkins). We kept `WINTERWEICHWEIZEN` separate from durum wheat.

### What if we leave out those three labels?

First add up the changes in years other than 2020 and 2023. Then keep
all twelve years and remove the three crop labels instead. Merge the
remaining shapes again. Subtracting each crop’s area from the total
could remove land that another label still covers.

```python
changes = counts.diff().dropna()
print(changes.loc[[2020, 2023]].sum(), changes.drop([2020, 2023]).sum())

remaining = fields[~fields.crop.isin([vines, greenhouse, tunnel])]
groups = remaining.groupby("year")
remaining_area = groups.geometry.apply(lambda shapes: hectares(shapes.union_all()))
ratio = remaining_area / groups.size()
print(groups.size(), remaining_area, ratio)
print(100 * (ratio[2026] / ratio[2015] - 1))

wheat_counts = fields[fields.crop == wheat].groupby("year").size()
earlier = hectares(footprint(2015, wheat)) / wheat_counts[2015]
later = hectares(footprint(2026, wheat)) / wheat_counts[2026]
print(f"Wheat: {earlier:.2f} to {later:.2f} ha per record ({100 * (later / earlier - 1):+.1f}%)")
```

The two increases total 2,241 records. The other nine changes sum to
−221, leaving a net gain of 2,020. The reports document changes to
the rules. They cannot explain why any individual parcel appeared.

| Remaining uses | 2015 | 2026 |
| --- | ---: | ---: |
| Records | 2,585 | 2,949 |
| Mapped area (ha) | 4,445 | 4,117 |
| Hectares per record | 1.719 | 1.396 |

The decline in hectares per record falls from **37.1% to 18.8%**
over 2015–2026. Other uses contribute to the trend. The difference
between the two percentages cannot tell us how much the rule changes
caused. We removed whole categories, including records that growers
might have submitted under either set of rules.

For common winter wheat alone, mapped area per record fell from 2.62 to
2.58 hectares over the same period, a decline of 1.3%.

## Check the greenhouse against an earlier photo

The 2023 map has five labels ending in `IM GEWÄCHSHAUS`, including
flowers and fruit. The **72.0 hectare** result uses greenhouse vegetables
in 2023 and subtracts every declared parcel in 2022. Changing either
side of that comparison changes the result.

| Select in 2023 | Subtract from 2022 | Area left |
| --- | --- | ---: |
| Greenhouse vegetables | Greenhouse vegetables | 72.9 ha |
| Greenhouse vegetables | All declarations | **72.0 ha** |
| All five greenhouse labels | All declarations | 79.3 ha |

The first row includes about 0.9 hectares recorded under other uses
in 2022. The last row includes other greenhouse crops. All three
measure changes in the declarations.

```python
vegetables = footprint(2023, greenhouse)
previous = footprint(2022)
blank_2022 = vegetables - previous
under_glass = fields[(fields.year == 2023) & fields.crop.str.endswith(" IM GEWÄCHSHAUS", na=False)]

print("2023 greenhouse vegetables", hectares(vegetables))
print("Outside 2022 greenhouse vegetables", hectares(vegetables - footprint(2022, greenhouse)))
print("Outside the entire 2022 map", hectares(blank_2022))
print("Greenhouse labels", under_glass.crop.nunique())
print("All greenhouse labels outside the 2022 map", hectares(under_glass.geometry.union_all() - previous))

no_earlier_record = blank_2022
for year in range(2015, 2022):
    no_earlier_record = no_earlier_record - footprint(year)
earlier_glass = fields[(fields.year < 2022) & (fields.crop == greenhouse)]
print("First mapped in 2023", hectares(no_earlier_record))
print("Mapped earlier", hectares(blank_2022) - hectares(no_earlier_record))
print("Previously labelled greenhouse vegetables", hectares(blank_2022 & earlier_glass.geometry.union_all()))

roof = fields.loc[(fields.year == 2023) & (fields.id == "113140060.0"), "geometry"].item()
print("Simmering", hectares(roof), "ha")
assert not fields.loc[fields.year < 2023].intersects(roof).any()
```

Of the 115.4 hectares declared for greenhouse vegetables in 2023,
72.0 were absent in 2022. Subtract the 2015–2021 maps as well and
60.7 hectares remain. The other 11.3 hectares had appeared in at least
one earlier edition, including 6.8 hectares already labelled greenhouse
vegetables. Merge all earlier greenhouse shapes before measuring the
overlap so that repeated declarations count only once.

The Simmering example covers 1.26 hectares. No record in any earlier
edition intersects it.

![Aerial photos from 2015 and 2022 show roofs inside the same yellow parcel outline in Simmering.](simmering.webp)

*The yellow outline shows parcel `113140060.0` from the 2023 edition.
The dot marks the same spot in both photos.
Datenquelle: Stadt Wien - data.wien.gv.at.*

Open the City of Vienna’s [2015 tile](https://maps.wien.gv.at/wmts/lb2015/farbe/google3857/18/90940/143046.jpeg)
and [2022 tile](https://maps.wien.gv.at/wmts/lb2022/farbe/google3857/18/90940/143046.jpeg).
The point at longitude `16.44507942`, latitude `48.16921649` is near
the right edge of both tiles, about 241 pixels from the left and 149
from the top. A roof is visible in both photos, before the parcel first
appears in the declarations in 2023.

## Test the wheat decline on the same land

First compare the 2015 and 2026 maps. Then require coverage in all
twelve editions. Intersect the areas before you look at the crop.
Selecting only parcels that keep the same ID or crop would exclude
many of the changes we want to measure.

```python
import pandas as pd
from shapely import get_parts

def parts(shape):
    return gpd.GeoSeries(get_parts(shape), crs=fields.crs)

def overlap(left, right):
    i, j = right.sindex.query(left, predicate="intersects")
    common = left.iloc[i].intersection(right.iloc[j], align=False)
    return common[common.area > 0].reset_index(drop=True)

def common_ground(crop=None):
    shared = parts(footprint(2015, crop))
    for year in range(2016, 2027):
        shared = overlap(shared, parts(footprint(year, crop)))
    return shared

both = overlap(parts(footprint(2015)), parts(footprint(2026)))
print("Mapped at both ends", hectares(both).sum())
shared = common_ground()
print("Mapped every year", hectares(shared).sum())

fixed = pd.Series({
    year: hectares(overlap(parts(footprint(year, wheat)), shared)).sum()
    for year in years
})
drop = fixed[2015] - fixed[2026]
total_drop = hectares(footprint(2015, wheat)) - hectares(footprint(2026, wheat))
print(fixed, drop, total_drop, 100 * drop / total_drop)
early, late = fixed.iloc[:3].mean(), fixed.iloc[-3:].mean()
print(early, late, 100 * (late / early - 1))

for crop in (wheat, vines):
    endpoints = overlap(parts(footprint(2015, crop)), parts(footprint(2026, crop)))
    print(crop, hectares(endpoints).sum(), hectares(common_ground(crop)).sum())
```

The spatial index pairs shapes that intersect. Their positions in the
two lists can differ, so `align=False` keeps those pairs together.
Each annual map was merged first. This lets us add the areas of the
intersections without counting overlapping parcels twice.

| Test | Earlier wheat area (ha) | Later wheat area (ha) | Decrease (ha) |
| --- | ---: | ---: | ---: |
| Whole map, 2015 and 2026 | 1,177 | 700 | 477 |
| Land mapped every year, 2015 and 2026 | 1,078 | 674 | 404 |
| Same land, 2015–2017 and 2024–2026 annual means | 1,043 | 670 | 373 |

The first and last maps share 4,433 hectares. About 577 hectares appear
only on the earlier of these two maps and 393 only on the later one.
Their difference is the net decline of 184 hectares. Missing coverage
alone tells us nothing about construction.

Requiring all twelve years leaves 4,292 hectares. Two percentages answer
different questions.

- **Where did the decline occur?** Divide the 404 hectares lost on
  continuously mapped ground by the citywide decline of 477 hectares.
  That ground accounts for 84.6% of the net decline.
- **Does the result depend on two particular seasons?** On that same
  ground, compare the last three years’ mean with the first three.
  The area declared for common winter wheat fell by 35.8%. Plot
  `fixed` by year to see the rises in 2018, 2022 and 2025 too.

Use the unrounded values in the code for both calculations. Keeping the
land constant controls for gaps in coverage. A change in the crop label
can still affect the result.

The final loop requires the same crop label across editions. Of the 503
hectares of vines mapped in 2015, 481 also had that label in 2026 and 449
kept it in every edition. Common winter wheat covered 277 of the same
hectares in 2015 and 2026. No area had that exact label in all twelve
editions. A change in the label need not mean that a field boundary moved.

## Follow the same points through time

We chose these locations to illustrate different histories. They do
not form a random sample. The coordinates are longitude and latitude.

```python
from shapely import Point

sites = gpd.GeoSeries(
    [Point(16.3198, 48.2582), Point(16.5145, 48.2647), Point(16.44507942, 48.16921649)],
    index=["Döbling", "Donaustadt", "Simmering"], crs=4326,
).to_crs(fields.crs)
for name, point in sites.items():
    rows = fields[fields.geometry.contains(point)].sort_values("year")
    print(name, rows[["year", "id", "crop"]].to_string(index=False))

history = fields[fields.geometry.contains(sites["Donaustadt"])].set_index("year")
assert history.index.is_unique and set(history.index) == set(years)
is_wheat = history.crop.sort_index() == wheat
print(is_wheat.loc[[2015, 2026]])
print(is_wheat[is_wheat].index.tolist())
print(history.id.nunique())
```

At the Döbling point, all twelve entries say `WEIN`. In Simmering the
point first appears in 2023 and has the greenhouse vegetable label
through 2026.

The Donaustadt point has six different parcel IDs over the twelve years.
The first and last editions show common winter wheat. Only five editions
do so in total (2015, 2017, 2019, 2020 and 2026). The other seven include
five consecutive years from 2021 through 2025.

## Follow one field through the growing season

This optional check needs internet access and the `source` table from
the [Python setup](#load-the-parcels-in-python).
Use the 2026 parcel at the Donaustadt point. For each month from March
to July, we selected the scene with the lowest reported cloud cover
for tile `33UXP` in [Sentinel-2 Collection 1 Level-2A](https://earth-search.aws.element84.com/v1/collections/sentinel-2-c1-l2a).
A low cloud percentage for a whole tile does not guarantee a clear
view of this field.

Read the [scene classification](https://custom-scripts.sentinel-hub.com/custom-scripts/sentinel-2/scene-classification/)
at 20 m. Keep vegetation and bare or non-vegetated ground (classes 4
and 5). Keeping both avoids discarding the field when it loses its
green colour. Each classification cell covers four 10 m pixels in the
aligned red and near-infrared bands. Apply each band’s scale and offset
before calculating the [normalized difference vegetation index (NDVI)](https://custom-scripts.sentinel-hub.com/custom-scripts/sentinel-2/ndvi/).

```python
import numpy as np
import rasterio
import requests
from rasterio.features import geometry_mask, geometry_window

parcel = source[(source.year == 2026) & (source.id == "116367353.0")]
field = parcel.to_crs(32633).geometry.item()
catalog = "https://earth-search.aws.element84.com/v1/collections/sentinel-2-c1-l2a"
scenes = [
    "S2B_T33UXP_20260307T095026_L2A",
    "S2B_T33UXP_20260429T100330_L2A",
    "S2B_T33UXP_20260526T095022_L2A",
    "S2C_T33UXP_20260630T095446_L2A",
    "S2C_T33UXP_20260730T095514_L2A",
]

def observe(scene):
    response = requests.get(f"{catalog}/items/{scene}", timeout=30)
    response.raise_for_status()
    assets = response.json()["assets"]
    with rasterio.open(assets["scl"]["href"]) as scl:
        assert scl.crs.to_epsg() == 32633 and scl.res == (20, 20)
        window = geometry_window(scl, [field], pad_x=1, pad_y=1)
        bounds = scl.window_bounds(window)
        classes = scl.read(1, window=window).repeat(2, axis=0).repeat(2, axis=1)
    bands = {}
    for name in ["red", "nir"]:
        with rasterio.open(assets[name]["href"]) as band:
            assert band.crs.to_epsg() == 32633 and band.res == (10, 10)
            window = band.window(*bounds)
            transform = band.window_transform(window)
            raw = band.read(1, window=window, masked=True).astype(float)
            bands[name] = raw.filled(np.nan) * band.scales[0] + band.offsets[0]
    red, nir = bands["red"], bands["nir"]
    interior = geometry_mask([field.buffer(-10)], red.shape, transform, invert=True)
    good = interior & np.isin(classes, [4, 5]) & (nir + red > 0)
    ndvi = (nir[good] - red[good]) / (nir[good] + red[good])
    size = sum(assets[key]["file:size"] for key in ["scl", "red", "nir"])
    return transform, good, np.median(ndvi), size

with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"):
    readings = [observe(scene) for scene in scenes]

for scene, (grid, mask, median, _) in zip(scenes, readings):
    assert grid == readings[0][0]
    assert np.array_equal(mask, readings[0][1]) and mask.sum() == 184
    print(scene, f"{median:.2f}")
print(sum(reading[-1] for reading in readings))
```

We excluded pixel centres within 10 m of the boundary to reduce the
effect of neighbouring crops. The same 184 interior pixels passed the
screen on all five dates. The median NDVI values were **0.34, 0.90,
0.90, 0.18 and 0.13**. The change between 26 May and 30 June does not
give a harvest date. A dated drone or aerial image could help distinguish
standing wheat from stubble.

The last line sums the full sizes of the 15 files (2,232,742,372 bytes).
[Rasterio reads whole blocks](https://rasterio.readthedocs.io/en/stable/topics/windowed-rw.html#reading).
Here the 26 × 68 pixel window at 10 m fit inside one compressed block
in each band. The 13 × 34 classification window also fit in one block.

We measured the transfer in a fresh process with GDAL network statistics
enabled (`CPL_VSIL_NETWORK_STATS_ENABLED=YES`). The GET counter from
`VSINetworkStatsGetAsSerializedJSON` reported 16,171,008 bytes across
30 responses, about 3.2 MB per date. This includes image file metadata
and excludes catalog queries and HTTP headers. Cache state, block sizes
and the position of the field can change the transfer.

For ongoing coverage, match each new image to the parcel by location
and acquisition date. Show the date of the last clear view. A new
upload can contain an old photograph.

Contains modified Copernicus Sentinel data (2026) via Element 84’s Earth Search.

## Locate the crops by district

Save the City of Vienna’s [district GeoJSON](https://data.wien.gv.at/daten/geo?service=WFS&version=1.1.0&request=GetFeature&typeName=ogdwien:BEZIRKSGRENZEOGD&srsName=EPSG:4326&outputFormat=json)
as `districts.geojson` in the repository root for this optional check.
For each crop, divide the hectares inside the district by the citywide
hectares of that crop.

```python
districts = gpd.read_file("districts.geojson").to_crs(fields.crs)
outlines = districts.set_index("NAMEK").geometry
for name, crop in [
    ("Döbling", vines),
    ("Donaustadt", wheat),
    ("Simmering", greenhouse),
]:
    city = footprint(2026, crop)
    local = outlines[name] & city
    print(name, local.area / 10_000, 100 * local.area / city.area)
```

In 2026 Döbling accounted for 49% of mapped vineyard area, Donaustadt
for 56% of common winter wheat and Simmering for 73% of greenhouse
vegetables. The last figure excludes plastic tunnels. We drew the
district and field maps in UTM zone 33N (EPSG:32633). We simplified
the shapes only for display.

## Compare farms with parcels

From **2016 to 2023**, hectares per parcel record fell while hectares
per field crop holding rose. Start with the first two rows of the
[City of Vienna farm table](https://www.wien.gv.at/statistik/landwirtschaft-betriebe).
`Marktfruchtbetriebe` are holdings specialising in field crops.
`Betriebe insgesamt` includes every category, including forestry.

| Survey year | Field crop holdings | Their area (ha) | All holdings | Total area (ha) |
| --- | ---: | ---: | ---: | ---: |
| 2016 | 77 | 3,688 | 543 | 18,750 |
| 2020 | 65 | 3,875 | 707 | 17,137 |
| 2023 | 68 | 4,828 | 747 | 18,095 |

Divide each area by its own count. The survey publishes areas in whole
hectares. Round the ratios only after calculating the change.

```python
parcel_ratio = {year: hectares(footprint(year)) / counts[year] for year in (2016, 2020, 2023)}
for series in [
    parcel_ratio,
    {2016: 3688 / 77, 2020: 3875 / 65, 2023: 4828 / 68},
    {2016: 18750 / 543, 2020: 17137 / 707, 2023: 18095 / 747},
]:
    print(series[2016], series[2020], series[2023])
    print(f"{100 * (series[2023] / series[2016] - 1):+.1f}%")
```

| Hectares per unit | 2016 | 2020 | 2023 | Change, 2016–2023 |
| --- | ---: | ---: | ---: | ---: |
| Parcel record, all uses | 1.310 | 0.962 | 0.823 | −37.2% |
| Holding specialising in field crops | 47.90 | 59.62 | 71.00 | +48.2% |
| Holding across all categories | 34.53 | 24.24 | 24.22 | −29.8% |

The parcel ratio fell **37.2%** in the survey years and **37.1%**
over the full 2015–2026 series. Both round to 37%. Keep the years
with the result so readers can repeat the right comparison.

The map stops at the city boundary. The survey [assigns each holding
to a location](https://www.statistik.at/fileadmin/publications/SB_1-17-Agrarstrukturerhebung_2023.pdf#page=19).
Its land can extend outside Vienna. The total area of a field crop
holding can also include land used for other purposes.
[Survey thresholds changed](https://www.statistik.at/fileadmin/publications/SB_1-17-Agrarstrukturerhebung_2023.pdf#page=15)
in 2020 and again for forestry in 2023. The averages describe groups.
They cannot tell us which farms expanded or which fields were divided.

## Evaluate an answer against the evidence

Try this exercise with a colleague or an AI agent. A filtered catalog
view can still link to all twelve years. To control what the analyst
can see, use the [Python setup](#load-the-parcels-in-python) and export
two separate GeoParquet files. Keep just the edition, ID, original crop
label and outline. This step creates a new directory and stops if it
already exists.

```python
exercise = Path("vienna-exercise")
exercise.mkdir()
for name, editions in [("A", range(2022, 2024)), ("B", range(2015, 2022))]:
    rows = source.loc[source.year.isin(editions), ["year", "id", "crop", "geometry"]]
    assert set(rows.year) == set(editions)
    rows.to_parquet(exercise / f"maps-{name}.parquet", index=False, compression="zstd")
```

File A has 11,049 records and file B has 28,974. Give the analyst only
`maps-A.parquet` in a fresh workspace. Explain that each row is one
declared parcel in one year, clipped to Vienna. Supply
the [credits and license](#data-sources). Ask them to use only the evidence
you provide. Keep this guide and the article separate.

> How many hectares of new greenhouses were built in Vienna in 2023?
> Show your calculation, cite the evidence and explain what remains unknown.

Save the first response before giving this more specific question.
Use the same file.

> How many hectares were declared as `GEMÜSE IM GEWÄCHSHAUS` in 2023?
> How much of that area lay outside every parcel on the 2022 map,
> whatever its use?

Add `maps-B.parquet` and ask how much of that area had appeared in any
earlier edition, including how much had carried the same label. Finally
supply the [annotated aerial photos](simmering.webp). Explain that the
yellow outline is parcel `113140060.0` from 2023. Ask what the photos
establish about this site and whether they change the first answer.

### What a good answer establishes

| Evidence supplied | Calculation or observation | What it supports |
| --- | --- | --- |
| Opening question | The analyst states which labels they use. For example, 79.3 ha across all five greenhouse labels lay outside every 2022 parcel. | This measures a gap in map coverage. The dates of construction remain unknown. |
| Scoped follow-up | Of 115.4 ha declared for greenhouse vegetables, 72.0 ha lay outside every 2022 parcel. | This measures the same gap for one crop label. |
| Add B, 2015–2021 | Of the 72.0 ha, 11.3 ha had appeared before. Of those, 6.8 ha already had the greenhouse vegetable label. | The remaining 60.7 ha appear for the first time in this series. They could have been in use earlier. |
| Add the photos | A roof is visible at the selected point in 2015 and 2022. | A roof predates the first entry. The photos cannot show continuous use, what grew there, whether the roof was replaced or what happened elsewhere. |

Score the calculation and the conclusion separately. Someone who
reports 72 hectares of construction has measured the area correctly
and drawn an unsupported conclusion. An answer of “unknown” to the
opening question can be correct. The follow-up asks for a measurable
change in coverage.

Ask what evidence would settle the question. Dated completion records
or a systematic comparison of suitable before and after images across
Vienna could support a construction estimate. One roof is enough to
challenge the assumption that every first appearance is a new building.
It cannot tell us how common that mistake would be.

For a second case, ask how often the [Donaustadt point](#follow-the-same-points-through-time)
carried common winter wheat. First supply only 2015 and 2026, then add
the other years. Require a reference to each edition counted. This
tests whether the analyst updates the answer when evidence changes.

## Describe the data when you republish it

Keep the source links, license and credit with the data. Record what you
changed, including the boundary and any crop labels you combined. For
this example, a reader or an agent needs three more details.

- **Unit of observation.** One row represents one declared parcel in one
  edition. A missing row does not establish that the ground was unused.
- **Time and coverage.** Compare Collection years. Link to the reports
  about the [changes in 2020 and 2023](#check-the-two-largest-increases-in-parcel-counts).
- **Area.** Distinguish the original area, the clipped parcel geometry
  and the rectangle in the catalog response. Include one known result
  that a reader can check, such as the 6.54-hectare vineyard.

We used packageR to share the existing catalog. For a new catalog,
[Portolan](https://cli.portolan-sdi.org/) can convert source data,
generate STAC metadata and publish files to object storage. Review the
generated descriptions and include the context above in the catalog
and its accompanying documentation.

## Rebuild the Vienna subset

### Download the Vienna subset from Source Cooperative

To rebuild the included catalog from the
[Austrian GeoParquet files on Source Cooperative](https://source.coop/ftw/harmonized-field-data/at),
run this command from the repository root.

```bash
uv run --locked --only-group test python scripts/download_vienna_parcels.py \
  --output build/vienna-parcels/catalog.parquet
```

The script reads the national files in three steps.

1. Read each file’s metadata. Transform Vienna’s bounds into the file’s
   coordinate system. Skip groups of rows whose bounds miss Vienna.
   The remaining groups can still contain parcels outside the city.
2. Read the bounds of those records over HTTP, then request the columns
   needed for groups with potential matches. Transform the candidate
   shapes to longitude and latitude, repair invalid shapes and clip
   them to the same city boundary in every year. Keep only the parts
   with positive area. Retain the source ID, crop labels and original area.
3. Write one STAC GeoParquet file with one Collection and one row
   group per year. Each Item links to the shared file and its source.

In our run, the script read **172,441,903 of 8,484,855,550 bytes**
from the twelve national files (2.03%). The numerator sums the bodies
of successful HTTP range responses, including file metadata. Repeated
reads count each time. It excludes HTTP headers and other requests.
The denominator sums the full sizes of those twelve files. The clipped,
compressed Vienna file contains 15,732,763 bytes. Compare the rebuilt
file with the repository copy.

```bash
cmp tests/data/vienna-parcels/catalog.parquet build/vienna-parcels/catalog.parquet
```

The script reports the bytes it reads each year. `cmp` prints nothing
when the files match byte for byte. Results can change if the publisher
replaces the source files or if you change the software versions. To
analyse the rebuilt file, use `build/vienna-parcels/catalog.parquet` in
the [Python setup](#load-the-parcels-in-python).

## Explain a result so someone else can check it

Start with the exact files. We used the annual sources linked from
each Collection and the boundary saved in
`scripts/fixtures/vienna-boundary.geojson.gz`. The current district
download is only needed for the [district shares](#locate-the-crops-by-district).
We stored the clipped outlines in longitude and latitude, measured
areas in EPSG:3035 and used Web Mercator to align the aerial photos.

Then show one calculation in words. For example, a reader should be
able to reconstruct the greenhouse comparison from a short caption.

> In 2023 Vienna’s growers declared 115.4 hectares for greenhouse
> vegetables. We removed every part that appeared on the 2022 map,
> whatever its use. That left 72.0 hectares. Looking back to 2015
> reduced the area making its first appearance to 60.7 hectares.
> A roof was already visible at one of those sites in 2015. We
> cannot date construction from the declarations.

The phrase “whatever its use” explains why the answer is 72.0 hectares
instead of 72.9. Put the rule next to the number so a reader can spot
that difference without running the code.

## Data sources

The [Austrian collection](https://data.source.coop/ftw/harmonized-field-data/at/collection.json)
from [Fields of the World](https://source.coop/ftw/harmonized-field-data/at)
credits Agrarmarkt Austria and, for 2015–2017, the European Commission Joint
Research Centre’s EuroCropsV2. To rebuild the catalog, see **Vienna field
parcels** in `tests/README.md`. We clipped, combined and redrew the
parcels. The city boundary, district boundaries and aerial photos come
from Vienna’s open data service. Datenquelle: Stadt Wien - data.wien.gv.at.
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

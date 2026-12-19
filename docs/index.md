# packageR

Use packageR to share files and folders from S3-compatible storage. Recipients
open a share link without a packageR account, subject to the deployment's
access rules. You can also set a share password.

The web interface also lets signed-in users browse and manage objects. A
Parquet catalog inside a package can provide [SpatioTemporal Asset Catalog
(STAC)](https://stacspec.org/) JSON under the share's access rules.

packageR previews JSON, Markdown, PDF, common image formats, and cloud-native
formats such as Cloud Optimized GeoTIFF (COG), Parquet, and GeoParquet.

Object operations pass through packageR. COG and Parquet previews and normal
downloads use presigned URLs; text content and some metadata
pass through the API:

```text
Object operations: Browser -> packageR API -> rclone VFS -> object storage
Direct previews and downloads: Browser -> object storage (presigned URL)
```

All users access storage through one S3 identity. Its storage policy controls
which buckets and objects packageR can access. User scopes, path rules, and
permissions further limit what each user can do. See
[Configuration](how-to-guides/configuration.md) for the full access model.

## Use cases

[Compare Vienna’s field maps](usecases/vienna-parcels/index.md) on your laptop
or a small cloud VM. Start with a few-minute Python example, then explore
the same data with packageR and STAC Browser.

## Choose a guide

- **Installation:** [Download and run](how-to-guides/get-started.md)
- **New users:** [Work with objects](how-to-guides/work-with-objects.md)
- **Data publishers:**
  [Package, share, and preview data](how-to-guides/share-and-preview-data.md)
- **Operators:** [Configuration](how-to-guides/configuration.md) and
  [Kubernetes](how-to-guides/kubernetes.md)
- **API clients:** [HTTP API](reference-guides/http-api.md)

![packageR public share directory](imgs/screenshots/vienna-s2l2a-26-directory.png)

# Download and run

## Connect to S3

For an existing S3 service, set its connection details in the terminal where
you will start packageR:

```bash
export AWS_ACCESS_KEY_ID='<your-access-key>'
export AWS_SECRET_ACCESS_KEY='<your-secret-key>'
export AWS_REGION='<your-region>'
export AWS_ENDPOINT_URL='https://<your-s3-endpoint>'
```

For AWS S3, run `unset AWS_ENDPOINT_URL`. The examples use a bucket named
`data`; replace that name with your bucket.

For development or a local demo, use the
[local setup in Contributing](https://github.com/versioneer-tech/package-r/blob/main/CONTRIBUTING.md#build-and-run).

## Binary

The Linux AMD64 binary is built on Ubuntu 24.04. It needs glibc 2.38 or newer
and libstdc++ with `GLIBCXX_3.4.32` support. Use [Docker](#docker) if the host
libraries do not meet these requirements.

Download and unpack the latest stable release:

```bash
curl -fL -o package-r.tar.gz \
  https://github.com/versioneer-tech/package-r/releases/latest/download/linux-amd64-package-r.tar.gz
tar -xzf package-r.tar.gz
./package-r version
```

Keep the database in the current directory so it survives temporary-directory
cleanup. Use the same path for setup and startup:

```bash
export PACKAGE_R_DATABASE=./package-r.db
./package-r config init --root=data
./package-r users add admin my-password \
  --perm.create=true \
  --perm.rename=true \
  --perm.modify=true \
  --perm.delete=true
./package-r shares add admin my-share /

./package-r
```

Open `http://127.0.0.1:8888` and sign in with `admin` and `my-password`.
Choose your own password before you expose the server. The share publishes
the whole `data` bucket, including files added later. It is available at
`http://127.0.0.1:8888/share/my-share/`.

For later runs, set the same `PACKAGE_R_DATABASE` path and run `./package-r`.
See [share maintenance](share-and-preview-data.md#maintain-a-share) to change
or remove a share.

## Docker

The image includes the required libraries. Use the same image and volume for
setup and startup. The volume keeps the database and caches between runs.

This example uses [docker host networking](https://docs.docker.com/engine/network/drivers/host/)
so packageR and the browser can reach S3 at the same address. Signed download
URLs also use this address.

```bash
image=ghcr.io/versioneer-tech/package-r:latest
docker pull "$image"
docker volume create package-r-state

docker run --rm -v package-r-state:/home/package-r "$image" \
  --database=/home/package-r/package-r.db config init --root=data
docker run --rm -v package-r-state:/home/package-r "$image" \
  --database=/home/package-r/package-r.db users add admin my-password \
  --perm.create=true --perm.rename=true --perm.modify=true --perm.delete=true
docker run --rm -v package-r-state:/home/package-r "$image" \
  --database=/home/package-r/package-r.db shares add admin my-share /

docker run --rm --name package-r \
  --network host \
  -v package-r-state:/home/package-r \
  -e PACKAGE_R_DATABASE=/home/package-r/package-r.db \
  -e PACKAGE_R_ADDRESS=127.0.0.1 -e PACKAGE_R_ROOT=data \
  -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e AWS_SESSION_TOKEN \
  -e AWS_REGION -e AWS_ENDPOINT_URL \
  "$image"
```

The browser and public-share URLs are the same as in the binary setup.
For hosted deployments, see the
[Kubernetes operator guide](https://package-r.versioneer.at/latest/how-to-guides/kubernetes/)
for an init-container example.

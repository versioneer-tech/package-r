export class PreviewRequestError extends Error {
  constructor(public readonly status: number) {
    super(`Preview request failed with HTTP ${status}`);
    this.name = "PreviewRequestError";
  }
}

export function isCompatiblePartialResponse(
  response: Response,
  start: number,
  end: number,
  objectSize: number
) {
  const contentRange = response.headers.get("content-range");
  return (
    [200, 206].includes(response.status) &&
    objectSize > end - start + 1 &&
    Number(response.headers.get("content-length")) === end - start + 1 &&
    (contentRange === null ||
      contentRange === `bytes ${start}-${end}/${objectSize}`)
  );
}

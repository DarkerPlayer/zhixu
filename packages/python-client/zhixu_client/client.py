from __future__ import annotations

from base64 import b64encode
from collections.abc import Iterable, Mapping
from urllib.parse import quote

import httpx

from .bundle import write_bundle
from .models import BundleAsset, capture_record, require_v1


def _validate_idempotency_key(key: str) -> None:
    if not isinstance(key, str) or not key:
        raise ValueError("idempotency_key must be a non-empty string")
    try:
        size = len(key.encode("utf-8"))
    except UnicodeEncodeError as error:
        raise ValueError("idempotency_key must be valid UTF-8") from error
    if size > 256:
        raise ValueError("idempotency_key exceeds 256 UTF-8 bytes")


class ZhixuClient:
    """A synchronous client for the public API. The caller supplies retry keys."""

    write_bundle = staticmethod(write_bundle)

    def __init__(
        self,
        base_url: str,
        token: str | None = None,
        *,
        timeout: float = 30,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        headers = {"Authorization": f"Bearer {token}"} if token else None
        self._http = httpx.Client(
            base_url=base_url,
            headers=headers,
            timeout=timeout,
            transport=transport,
            trust_env=False,
        )

    def __enter__(self) -> ZhixuClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def _request(self, method: str, path: str, **kwargs):
        response = self._http.request(method, path, **kwargs)
        response.raise_for_status()
        return response.json()

    def capabilities(self) -> dict:
        result = self._request("GET", "/v1/capabilities")
        require_v1(result)
        return result

    def capture(self, record: Mapping, assets: Iterable[BundleAsset], idempotency_key: str) -> dict:
        _validate_idempotency_key(idempotency_key)
        document = capture_record(record)
        payload = []
        for asset in assets:
            metadata = asset.metadata()
            if metadata["record_id"] != document["record_id"]:
                raise ValueError("asset record_id must match the captured record")
            payload.append({**metadata, "data": b64encode(asset.data).decode("ascii")})
        result = self._request(
            "POST",
            "/v1/records/capture",
            json={"record": document, "assets": payload, "idempotency_key": idempotency_key},
        )
        require_v1(result)
        return result

    def search(self, query: str, *, limit: int | None = None):
        params = {"q": query}
        if limit is not None:
            params["limit"] = limit
        return self._request("GET", "/v1/search", params=params)

    def read_evidence(self, citation_id: str) -> dict:
        if not citation_id or citation_id in {".", ".."}:
            raise ValueError("citation_id must identify a citation")
        return self._request("GET", f"/v1/evidence/{quote(citation_id, safe='')}")

    def submit_job(self, request: Mapping) -> dict:
        result = self._request("POST", "/v1/jobs", json=dict(request))
        require_v1(result)
        return result

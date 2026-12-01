"""Stratum pool configuration tool (PUT /api/system/pools/{index})."""

from __future__ import annotations

from bitaxe_mcp import client
from bitaxe_mcp.server import mcp

# Pool-schema fields copied from the live slot when rewriting it. The
# firmware's PUT replaces the whole slot, so every field we do not carry over
# would be reset to a firmware default. stratumPassword is deliberately
# absent: GET masks it ("*****"), so it is always set from the caller.
_POOL_FIELDS = (
    "stratumProtocol",
    "stratumURL",
    "stratumPort",
    "stratumUser",
    "stratumSuggestedDifficulty",
    "stratumExtranonceSubscribe",
    "stratumTLS",
    "stratumCert",
    "stratumDecodeCoinbase",
    "stratumV2ChannelType",
    "stratumV2AuthorityPubkey",
    "stratumV2RequireAuth",
)


def _merge_slot(current: dict, index: int, changes: dict) -> dict:
    """Build the full PUT payload for slot *index*: live fields overlaid with *changes*."""
    payload = {key: current[key] for key in _POOL_FIELDS if key in current}
    payload.update(changes)
    payload["id"] = index
    return payload


async def _put_slot(miner: str, index: int, payload: dict) -> dict:
    resp = await client._http_request("put", miner, f"/api/system/pools/{index}", json=payload)
    resp.raise_for_status()
    return {"slot": index, "applied": payload, "response": client._response_json(resp)}


@mcp.tool()
async def bitaxe_set_pool(
    miner: str,
    url: str,
    port: int | None = None,
    user: str | None = None,
    pass_: str = "x",
    fallback_url: str | None = None,
    fallback_port: int | None = None,
    fallback_user: str | None = None,
) -> str:
    """Configure the primary and/or fallback stratum pool on *miner*.
    Args:
        miner: the name of the miner whose pool config will be updated
        url: The primary pool's url
        port: The primary pool's port number
        user: The primary pool worker name (optional)
        pass_: The primary pool password (default "x"; the firmware never
            returns the stored password, so omitting this overwrites it with "x" —
            pass the real password if your pool requires one)
        fallback_url: The fallback pool's url
        fallback_port: The fallback pool's port number
        fallback_user: The fallback pool worker name (optional)

    *url* is required.  Optional fields allow a partial update: the tool reads
    the miner's current pool slots, merges the provided fields into the
    primary slot (``primaryPoolIndex``) and, when a ``fallback_*`` field is
    given, the fallback slot (``secondaryPoolIndex``), then writes each
    changed slot with ``PUT /api/system/pools/{index}``.  Unspecified fields
    keep their current values.

    On pre-slot firmware (no ``pools`` in the info response) the settings are
    sent as a legacy ``PATCH /api/system`` body instead.
    """
    info_resp = await client._http_request("get", miner, "/api/system/info")
    info_resp.raise_for_status()
    info = info_resp.json()
    pools = info.get("pools")

    primary_changes: dict = {"stratumURL": url, "stratumPassword": pass_}
    if port is not None:
        primary_changes["stratumPort"] = port
    if user is not None:
        primary_changes["stratumUser"] = user

    if not pools:
        # Pre-slot firmware: legacy camelCase settings via PATCH.
        body: dict = {
            "stratumURL": url,
            "stratumPassword": pass_,
            **({"stratumPort": port} if port is not None else {}),
            **({"stratumUser": user} if user is not None else {}),
            **({"fallbackStratumURL": fallback_url} if fallback_url is not None else {}),
            **({"fallbackStratumPort": fallback_port} if fallback_port is not None else {}),
            **({"fallbackStratumUser": fallback_user} if fallback_user is not None else {}),
        }
        resp = await client._http_request("patch", miner, "/api/system", json=body)
        resp.raise_for_status()
        return client._format_json({"applied": body, "response": client._response_json(resp)})

    by_id = {slot.get("id"): slot for slot in pools}
    primary_index = info.get("primaryPoolIndex", pools[0].get("id", 0))
    primary_slot = by_id.get(primary_index, pools[0])
    results = [await _put_slot(miner, primary_index, _merge_slot(primary_slot, primary_index, primary_changes))]

    fallback_changes: dict = {}
    if fallback_url is not None:
        fallback_changes["stratumURL"] = fallback_url
    if fallback_port is not None:
        fallback_changes["stratumPort"] = fallback_port
    if fallback_user is not None:
        fallback_changes["stratumUser"] = fallback_user
    if fallback_changes:
        fallback_index = info.get("secondaryPoolIndex", 1)
        fallback_slot = by_id.get(fallback_index, {})
        results.append(await _put_slot(miner, fallback_index, _merge_slot(fallback_slot, fallback_index, fallback_changes)))

    return client._format_json({"slots": results})

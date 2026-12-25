"""In-process fake TMS (httpx.MockTransport). WHY: Phase 1 + failure tests run
offline in CI; only scripts/ may touch the real sandbox."""

from __future__ import annotations

import json

import httpx

from core.tms import idempotency_key


class FakeTMS:
    def __init__(self, friendly_pincodes: bool = False) -> None:
        self.fail_500_times = 0
        self.fail_429_times = 0
        self.drop_write_response_once = False
        self.friendly_pincodes = friendly_pincodes
        self.requests: list[dict] = []
        self.writes: list[dict] = []  # applied writes (even when the response is "lost")
        self.seen_keys: dict[str, dict] = {}
        self.shipments: dict[str, dict] = {}
        self.pincodes: dict[str, bool] = {"400013": True, "560038": True}

    def seed_ndr(self, awb: str, ndr_id: str = "NDR1", **kw) -> dict:
        ndr = {
            "ndr_id": ndr_id, "awb": awb, "brand": "TestBrand",
            "reason_code": "CUSTOMER_NOT_REACHABLE", "attempt_no": 1,
            "payment_mode": "COD", "cod_amount": 500,
            "customer": {"name": "Test User", "phone": "9000000001", "preferred_language": None},
            "address": {"line1": "1 Main St", "city": "Mumbai", "pincode": "400013"},
            **kw,
        }
        ship = {
            "awb": awb, "status": "NDR", "payment_mode": "COD",
            "address": dict(ndr["address"]), "next_attempt": None,
            "opted_out": False, "timeline": [{"at": "t", "event": "DELIVERY_FAILED", "detail": ndr["reason_code"]}],
        }
        self.shipments[awb] = ship
        self._ndr = ndr
        return ndr

    # -- transport ---------------------------------------------------------
    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append({"method": request.method, "path": request.url.path,
                                  "params": dict(request.url.params),
                                  "key": request.headers.get("Idempotency-Key")})
            path = request.url.path
            if self.fail_429_times > 0 and request.method == "GET":
                self.fail_429_times -= 1
                return httpx.Response(429, json={"error": {"code": "RATE_LIMITED", "message": "slow down"}},
                                       headers={"retry-after": "1"})
            if self.fail_500_times > 0:
                self.fail_500_times -= 1
                return httpx.Response(500, json={"error": {"code": "INTERNAL", "message": "boom"}})
            if path == "/v1/ndr":
                awb = request.url.params.get("awb")
                data = [self._ndr] if hasattr(self, "_ndr") and (not awb or self._ndr["awb"] == awb) else []
                return httpx.Response(200, json={"data": data, "page": 1, "per_page": 50,
                                                 "total": len(data), "next_page": None})
            if path.startswith("/v1/shipments/") and request.method == "GET":
                awb = path.split("/")[3]
                if awb not in self.shipments:
                    return httpx.Response(404, json={"error": {"code": "NOT_FOUND", "message": awb}})
                return httpx.Response(200, json=self.shipments[awb])
            if path.startswith("/v1/pincodes/"):
                pin = path.split("/")[-1]
                if self.friendly_pincodes and len(pin) == 6 and pin.isdigit():
                    return httpx.Response(200, json={"pincode": pin, "valid": True, "serviceable": True})
                return httpx.Response(200, json={"pincode": pin, "valid": True,
                                                 "serviceable": self.pincodes.get(pin, False)})
            if path.startswith("/v1/shipments/") and request.method == "POST":
                parts = path.split("/")
                awb, kind = parts[3], {"reattempt": "reattempt", "address": "address",
                                        "payment-mode": "payment-mode", "rto": "rto", "opt-out": "opt-out"}[parts[4]]
                body = json.loads(request.content or b"{}")
                key = request.headers.get("Idempotency-Key", "")
                if key in self.seen_keys:
                    return httpx.Response(200, json=self.seen_keys[key], headers={"idempotent-replay": "true"})
                ship = self.shipments[awb]
                if kind == "reattempt":
                    ship["next_attempt"] = {"date": body["date"], "slot": body["slot"]}
                    ship["status"] = "REATTEMPT_SCHEDULED"
                    ship["timeline"].append({"at": "t", "event": "REATTEMPT_SCHEDULED",
                                             "detail": f"{body['date']} {body['slot']}"})
                elif kind == "address":
                    ship["address"] = {**ship["address"], **body}
                    ship["timeline"].append({"at": "t", "event": "ADDRESS_UPDATED", "detail": body.get("pincode", "")})
                elif kind == "payment-mode":
                    ship["payment_mode"] = "prepaid"
                    ship["timeline"].append({"at": "t", "event": "PREPAID", "detail": "link sent"})
                elif kind == "rto":
                    ship["status"] = "RTO"
                    ship["timeline"].append({"at": "t", "event": "RTO", "detail": body.get("reason", "")})
                elif kind == "opt-out":
                    ship["opted_out"] = True
                    ship["timeline"].append({"at": "t", "event": "OPTED_OUT", "detail": ""})
                out = dict(ship)
                self.seen_keys[key] = out
                self.writes.append({"awb": awb, "kind": kind, "key": key, "body": body})
                if self.drop_write_response_once:
                    self.drop_write_response_once = False
                    raise httpx.ConnectError("connection lost after apply", request=request)
                return httpx.Response(200, json=out)
            return httpx.Response(404, json={"error": {"code": "NOT_FOUND", "message": path}})

        return httpx.MockTransport(handler)

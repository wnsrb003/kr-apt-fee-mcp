"""Response parsing — the shapes data.go.kr really returns."""

from __future__ import annotations

import json

import pytest

from kr_apt_fee_mcp.kapt import amount_from_row, explain_error, parse_response

JSON_ONE = {
    "response": {
        "header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."},
        "body": {
            "items": {"item": {"kaptCode": "A1", "sLevy": "7000000"}},
            "numOfRows": 1,
            "pageNo": 1,
            "totalCount": 1,
        },
    }
}

JSON_MANY = {
    "response": {
        "header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."},
        "body": {"items": {"item": [{"kaptCode": "A1"}, {"kaptCode": "A2"}]}, "totalCount": 2},
    }
}

XML_ONE = """<?xml version="1.0" encoding="UTF-8"?>
<response>
  <header><resultCode>00</resultCode><resultMsg>NORMAL SERVICE.</resultMsg></header>
  <body>
    <items>
      <item><kaptCode>A1</kaptCode><kaptName>테스트아파트</kaptName><sLevy>7000000</sLevy></item>
    </items>
    <numOfRows>1</numOfRows><pageNo>1</pageNo><totalCount>1</totalCount>
  </body>
</response>"""

XML_MANY = """<?xml version="1.0" encoding="UTF-8"?>
<response>
  <header><resultCode>00</resultCode><resultMsg>NORMAL SERVICE.</resultMsg></header>
  <body><items>
    <item><kaptCode>A1</kaptCode></item>
    <item><kaptCode>A2</kaptCode></item>
  </items><totalCount>2</totalCount></body>
</response>"""

XML_ERROR = """<?xml version="1.0" encoding="UTF-8"?>
<OpenAPI_ServiceResponse>
  <cmmMsgHeader>
    <errMsg>NO_OPENAPI_SERVICE_ERROR</errMsg>
    <returnAuthMsg>해당 오픈API 서비스가 없거나 폐기됨</returnAuthMsg>
    <returnReasonCode>12</returnReasonCode>
  </cmmMsgHeader>
</OpenAPI_ServiceResponse>"""


class TestJsonSuccess:
    def test_single_item_is_wrapped_in_a_list(self):
        parsed = parse_response(json.dumps(JSON_ONE, ensure_ascii=False))
        assert parsed["error"] is None
        assert len(parsed["items"]) == 1
        assert parsed["items"][0]["sLevy"] == "7000000"

    def test_total_count(self):
        assert parse_response(json.dumps(JSON_ONE))["total_count"] == 1

    def test_item_list(self):
        parsed = parse_response(json.dumps(JSON_MANY))
        assert [row["kaptCode"] for row in parsed["items"]] == ["A1", "A2"]

    def test_empty_items_string(self):
        payload = {"response": {"header": {"resultCode": "00"}, "body": {"items": "", "totalCount": 0}}}
        parsed = parse_response(json.dumps(payload))
        assert parsed["items"] == []
        assert parsed["error"] is None

    def test_missing_body(self):
        parsed = parse_response(json.dumps({"response": {"header": {"resultCode": "00"}}}))
        assert parsed["items"] == []


class TestJsonError:
    def test_code_30_envelope(self):
        payload = {
            "OpenAPI_ServiceResponse": {
                "cmmMsgHeader": {
                    "errMsg": "SERVICE_KEY_IS_NOT_REGISTERED_ERROR",
                    "returnAuthMsg": "등록되지 않은 서비스키",
                    "returnReasonCode": "30",
                }
            }
        }
        parsed = parse_response(json.dumps(payload, ensure_ascii=False))
        assert parsed["error"] == ("30", "등록되지 않은 서비스키")

    def test_result_code_12_in_header(self):
        payload = {"response": {"header": {"resultCode": "12", "resultMsg": "NO_OPENAPI_SERVICE_ERROR"}}}
        parsed = parse_response(json.dumps(payload))
        assert parsed["error"][0] == "12"

    def test_ok_code_is_not_an_error(self):
        assert parse_response(json.dumps(JSON_ONE))["error"] is None


class TestXml:
    def test_single_item(self):
        parsed = parse_response(XML_ONE)
        assert parsed["format"] == "xml"
        assert parsed["error"] is None
        assert parsed["items"][0]["kaptName"] == "테스트아파트"

    def test_many_items(self):
        parsed = parse_response(XML_MANY)
        assert [row["kaptCode"] for row in parsed["items"]] == ["A1", "A2"]

    def test_error_envelope(self):
        parsed = parse_response(XML_ERROR)
        assert parsed["error"][0] == "12"
        assert "폐기" in parsed["error"][1]

    def test_broken_xml(self):
        parsed = parse_response("<response><body>")
        assert parsed["items"] == []
        assert parsed["error"][0] is None


class TestBadBodies:
    def test_not_json(self):
        parsed = parse_response("this is not json")
        assert parsed["items"] == []
        assert "unparseable" in parsed["error"][1]

    def test_empty_string(self):
        assert parse_response("")["items"] == []

    def test_json_list_body(self):
        assert parse_response("[1,2,3]")["items"] == []


class TestAmountFromRow:
    def test_declared_fields_are_summed(self):
        row = {"kaptCode": "A1", "pay": "100", "sundryCost": "50", "bonus": "0"}
        amount, used, heuristic = amount_from_row(row, ("pay", "sundryCost", "bonus"))
        assert amount == 150
        assert used == ["pay", "sundryCost", "bonus"]
        assert heuristic is False

    def test_empty_string_is_skipped_not_zero(self):
        amount, used, _ = amount_from_row({"pay": "100", "bonus": ""}, ("pay", "bonus"))
        assert amount == 100
        assert used == ["pay"]

    def test_missing_fields_are_skipped(self):
        amount, used, _ = amount_from_row({"pay": "100"}, ("pay", "bonus"))
        assert amount == 100
        assert used == ["pay"]

    def test_unknown_field_names_fall_back_to_all_numerics(self):
        row = {"kaptCode": "A1", "kaptName": "테스트", "cleaningFee": "10", "extraFee": "5"}
        amount, used, heuristic = amount_from_row(row, ("cleaningCost",))
        assert amount == 15
        assert heuristic is True
        assert set(used) == {"cleaningFee", "extraFee"}

    def test_no_numbers_at_all(self):
        amount, used, heuristic = amount_from_row({"kaptCode": "A1", "kaptName": "x"}, ("missing",))
        assert amount is None
        assert used == []
        assert heuristic is False

    def test_identity_fields_not_summed(self):
        row = {"kaptCode": "12345", "searchDate": "202610", "guardCost": "40"}
        amount, used, heuristic = amount_from_row(row, ("securityCost",))
        assert amount == 40
        assert used == ["guardCost"]
        assert heuristic is True


class TestExplainError:
    @pytest.mark.parametrize("code", ["30", "20", "12", "22", "23", "10"])
    def test_known_codes_have_hints(self, code):
        message = explain_error(code, "raw")
        assert code in message
        assert "raw" in message

    def test_unknown_code(self):
        assert "공공데이터포털" in explain_error("99")

    def test_no_code_returns_message(self):
        assert explain_error(None, "boom") == "boom"

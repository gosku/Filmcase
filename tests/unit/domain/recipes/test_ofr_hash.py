import hashlib
import json

from src.domain.recipes import ofr


class TestComputeOfrHash:
    def test_returns_sha256_of_canonical_compact_sorted_json(self) -> None:
        settings = {"film_simulation": "Provia", "sharpness": 0, "clarity": -2}

        result = ofr.compute_ofr_hash(ofr_settings=settings)

        expected_canonical = '{"clarity":-2,"film_simulation":"Provia","sharpness":0}'
        expected = hashlib.sha256(expected_canonical.encode("utf-8")).hexdigest()
        assert result == expected

    def test_is_independent_of_key_order(self) -> None:
        a = ofr.compute_ofr_hash(ofr_settings={"color": 1, "sharpness": 2})
        b = ofr.compute_ofr_hash(ofr_settings={"sharpness": 2, "color": 1})

        assert a == b

    def test_differs_when_a_value_differs(self) -> None:
        a = ofr.compute_ofr_hash(ofr_settings={"sharpness": 1})
        b = ofr.compute_ofr_hash(ofr_settings={"sharpness": 2})

        assert a != b

    def test_distinguishes_int_from_float_value(self) -> None:
        # 0 and 0.0 serialize differently in JSON, so a half-step that lands on
        # a whole number must be emitted as an int upstream for a stable hash.
        a = ofr.compute_ofr_hash(ofr_settings={"highlight": 0})
        b = ofr.compute_ofr_hash(ofr_settings={"highlight": 0.0})

        assert a != b

    def test_output_is_lowercase_hex_of_expected_length(self) -> None:
        result = ofr.compute_ofr_hash(ofr_settings={"film_simulation": "Velvia"})

        assert len(result) == 64
        assert result == result.lower()
        # Parses as hex.
        int(result, 16)

    def test_matches_a_hand_computed_digest(self) -> None:
        canonical = json.dumps(
            {"film_simulation": "Acros STD"}, sort_keys=True, separators=(",", ":")
        )
        assert ofr.compute_ofr_hash(ofr_settings={"film_simulation": "Acros STD"}) == (
            hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        )

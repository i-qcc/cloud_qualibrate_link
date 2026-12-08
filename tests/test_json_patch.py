import json
from types import SimpleNamespace

import pytest

from iqcc_qualibrate2cloud import qualibrate_cloud_handler as handler_module
from iqcc_qualibrate2cloud import QualibrateCloudHandler
from iqcc_qualibrate2cloud.json_patch import apply_patch, make_patch

from test_handler import FakeDataService

OLD = {
    "qubits": {
        "q1": {"f_01": 5.0e9, "T1": 2e-5, "gates": [1, 2, 3]},
        "q/2~": {"x": True, "y": None},
    },
    "pairs": [{"a": 1}, {"a": 2}],
    "removed": "gone",
}


@pytest.mark.parametrize(
    "new",
    [
        OLD,
        {**OLD, "removed": "changed"},
        {k: v for k, v in OLD.items() if k != "removed"},
        {**OLD, "added": {"nested": [1, 2]}},
        {**OLD, "pairs": [{"a": 1}, {"a": 3}]},
        {**OLD, "pairs": [{"a": 1}]},
        {**OLD, "qubits": {**OLD["qubits"], "q1": {"f_01": 5.1e9}}},
        {**OLD, "qubits": {**OLD["qubits"], "q/2~": {"x": 1, "y": 0.0}}},
        [1, 2],
    ],
)
def test_patch_round_trip(new):
    patch = make_patch(OLD, new)
    result = apply_patch(OLD, patch)
    assert json.dumps(result, sort_keys=True) == json.dumps(new, sort_keys=True)
    assert OLD["removed"] == "gone"  # reference untouched


def test_equal_documents_give_empty_patch():
    assert make_patch(OLD, json.loads(json.dumps(OLD))) == []


class FakeStateService(FakeDataService):
    def get_latest(self, datatype):
        matches = [d for d in self.datasets.values() if d.type == datatype]
        return matches[-1] if matches else None


@pytest.fixture
def fake_stores(monkeypatch):
    data, state = FakeDataService(), FakeStateService()
    monkeypatch.setattr(
        handler_module,
        "IQCC_Cloud",
        lambda **kwargs: SimpleNamespace(data=data, state=state),
    )
    return data, state


@pytest.fixture
def node_dir(tmp_path):
    node = tmp_path / "#1_test_node"
    (node / "quam_state").mkdir(parents=True)
    (node / "node.json").write_text(
        json.dumps({"metadata": {"name": "test_node"}})
    )
    (node / "quam_state" / "state.json").write_text(
        json.dumps({"qubits": {"q1": {"f_01": 5.1e9, "T1": 2e-5}}})
    )
    (node / "quam_state" / "wiring.json").write_text(
        json.dumps({"wiring": {"q1": "con1"}})
    )
    return node


def _children(data, datatype):
    return [d for d in data.datasets.values() if d.type == datatype]


def test_state_and_wiring_uploaded_as_patch(fake_stores, node_dir, tmp_path):
    data, state = fake_stores
    state.push("wiring", {"wiring": {"q1": "con1"}})
    state.push("state", {"qubits": {"q1": {"f_01": 5.0e9, "T1": 2e-5}}})

    QualibrateCloudHandler(str(node_dir)).upload_to_cloud("backend")

    state_payload = _children(data, "state")[0].data
    wiring_payload = _children(data, "wiring")[0].data
    assert state_payload["__type__"] == handler_module.JSON_PATCH_TYPE
    assert state_payload["reference"] == {
        "store": "state",
        "datatype": "state",
        "id": 2,
    }
    assert state_payload["patch"] == [
        {"op": "replace", "path": "/qubits/q1/f_01", "value": 5.1e9}
    ]
    assert wiring_payload["reference"]["id"] == 1
    assert wiring_payload["patch"] == []

    # Download restores the full documents.
    out = tmp_path / "out"
    out.mkdir()
    qc = SimpleNamespace(data=data, state=state)
    QualibrateCloudHandler._save_experiment_data(qc, 1, out)
    for name in ("state.json", "wiring.json"):
        assert json.loads((out / "quam_state" / name).read_text()) == (
            json.loads((node_dir / "quam_state" / name).read_text())
        )

    node_state, node_wiring = QualibrateCloudHandler.get_node_quam_state(
        "backend", 1
    )
    assert node_state == {"qubits": {"q1": {"f_01": 5.1e9, "T1": 2e-5}}}
    assert node_wiring == {"wiring": {"q1": "con1"}}


def test_full_upload_without_reference(fake_stores, node_dir):
    data, _ = fake_stores
    QualibrateCloudHandler(str(node_dir)).upload_to_cloud("backend")
    assert _children(data, "state")[0].data == {
        "qubits": {"q1": {"f_01": 5.1e9, "T1": 2e-5}}
    }


def test_patch_opt_out(fake_stores, node_dir):
    data, state = fake_stores
    state.push("state", {"qubits": {}})
    QualibrateCloudHandler(str(node_dir)).upload_to_cloud(
        "backend", quam_as_patch=False
    )
    assert "__type__" not in _children(data, "state")[0].data


def test_tampered_patch_is_rejected(fake_stores):
    _, state = fake_stores
    reference = state.push("state", {"a": 1})
    payload = QualibrateCloudHandler.encode_patch({"a": 2}, reference, "state")
    payload["patch"][0]["value"] = 3
    qc = SimpleNamespace(state=state)
    with pytest.raises(ValueError, match="sha256"):
        QualibrateCloudHandler.resolve_quam_document(qc, payload)

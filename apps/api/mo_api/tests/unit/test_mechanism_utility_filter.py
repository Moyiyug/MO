import pytest

from mo_api.services.mechanism.trace import is_utility_symbol


@pytest.mark.parametrize("name", [
    "ultralytics.utils.__init__.colorstr", "ultralytics.utils.torch_utils.autocast",
    "ultralytics.utils.torch_utils.unset_deterministic", "BaseModel._profile_one_layer",
    "utils.torch_utils.time_sync", "utils.general.strip_optimizer", "llama_model::print_info",
    "llama_batch_allocr::ubatch_print", "ggml_graph_dump_dot", "naive_trie::insert",
    "LOGGER", "set_logging", "debugPrint", "utils.general.init_seeds", "ddp_cleanup", "unwrap_model", "ultralytics.utils.tqdm.TQDM.set_description",
])
def test_utility_helpers_filtered(name):
    assert is_utility_symbol(name)


@pytest.mark.parametrize("name", [
    "HierarchicalNSW::searchBaseLayer", "HierarchicalNSW::addPointWithLevel", "IndexIVF::search",
    "SerialTreeLearner::Train", "GBTree::DoBoost", "utils.general.non_max_suppression",
    "llama_decode", "llama_model_base::load_tensors", "selective_scan_fwd", "mha_fwd",
    "AnnoyIndex::_make_tree", "two_means", "DetectMultiBackend.forward", "log2_capacity_to_log2_nbucket", "fvec_L2sqr",
])
def test_core_functions_kept(name):
    assert not is_utility_symbol(name)


def test_plumbing_helpers_are_utility():
    from mo_api.services.mechanism.trace import is_utility_symbol as u
    for q in ("ModelEMA.update_attr", "generate_ddp_command", "llama_batch_allocr::clear",
              "llama_batch_allocr::split_reset", "Sampler.set_epoch"):
        assert u(q), q
    for q in ("llama_decode", "SerialTreeLearner::Train", "searchBaseLayer", "two_means",
              "mha_fwd", "LLM.generate", "Booster.update"):
        assert not u(q), q

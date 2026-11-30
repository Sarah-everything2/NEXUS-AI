import unittest

from integrations.media_generation.catalog import (
    get_video_model,
    get_video_models_for_mode,
    list_video_models,
    validate_catalogue,
)


class VideoModelCatalogueTests(unittest.TestCase):

    def test_catalogue_passes_integrity_validation(self):
        self.assertTrue(validate_catalogue())

    def test_catalogue_contains_initial_research_candidates(self):
        models = {item["name"] for item in list_video_models()}
        self.assertIn("Wan 2.1", models)
        self.assertIn("LTX-2.5", models)
        self.assertIn("HunyuanVideo", models)

    def test_text_to_video_filter(self):
        models = get_video_models_for_mode("text_to_video")
        self.assertTrue(models)
        self.assertTrue(
            all("text_to_video" in item["generation_modes"] for item in models)
        )

    def test_image_to_video_filter(self):
        models = get_video_models_for_mode("image_to_video")
        self.assertIn("Wan 2.1", [item["name"] for item in models])

    def test_unknown_model_is_rejected(self):
        with self.assertRaises(KeyError):
            get_video_model("unknown_model")

    def test_unsupported_mode_is_rejected(self):
        with self.assertRaises(ValueError):
            get_video_models_for_mode("video_to_video")

    def test_records_are_returned_as_copies(self):
        record = get_video_model("wan2_1")
        record["approved_for_generation"] = True
        self.assertFalse(get_video_model("wan2_1")["approved_for_generation"])

    def test_no_model_is_automatically_approved_or_downloaded(self):
        for model in list_video_models():
            self.assertFalse(model["automatic_download"])
            self.assertFalse(model["approved_for_generation"])


if __name__ == "__main__":
    unittest.main()

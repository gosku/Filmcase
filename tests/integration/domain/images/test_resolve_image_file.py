from pathlib import Path

import pytest

from src.domain.images import queries as image_queries
from tests.factories import ImageFactory

pytestmark = pytest.mark.django_db


class TestResolveImageFile:
    def test_returns_the_path_and_content_type_for_an_existing_file(self, tmp_path: Path) -> None:
        file_path = tmp_path / "photo.jpg"
        file_path.write_bytes(b"jpeg-bytes")
        image = ImageFactory(filepath=str(file_path))

        servable = image_queries.resolve_image_file(image=image)

        assert servable.path == file_path
        assert servable.content_type == "image/jpeg"

    def test_falls_back_to_jpeg_for_an_unknown_extension(self, tmp_path: Path) -> None:
        file_path = tmp_path / "photo.unknownext"
        file_path.write_bytes(b"bytes")
        image = ImageFactory(filepath=str(file_path))

        servable = image_queries.resolve_image_file(image=image)

        assert servable.content_type == "image/jpeg"

    def test_raises_when_the_file_is_missing_from_disk(self, tmp_path: Path) -> None:
        image = ImageFactory(filepath=str(tmp_path / "gone.jpg"))

        with pytest.raises(image_queries.ImageFileNotFound):
            image_queries.resolve_image_file(image=image)

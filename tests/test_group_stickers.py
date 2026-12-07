from io import BytesIO

import pytest
from PIL import Image, ImageDraw

from server.imaging import group_grid_subjects, prepare_pack


def fixture_grid():
    image = Image.new('RGBA', (600, 600))
    draw = ImageDraw.Draw(image)
    for row in range(3):
        for column in range(3):
            x, y = column * 200, row * 200
            draw.ellipse((x + 32, y + 60, x + 82, y + 145), fill='orange')
            draw.ellipse((x + 111, y + 42, x + 164, y + 145), fill='navy')
    return image


def test_group_pack_preserves_separate_members_in_every_sticker(tmp_path):
    image = fixture_grid().resize((1200, 1200), Image.Resampling.NEAREST)
    source = BytesIO()
    image.save(source, format='PNG')
    prepare_pack(source.getvalue(), tmp_path, captions=False, group_cells=True)
    for cell in range(1, 10):
        with Image.open(tmp_path / f'sticker-{cell}.png') as sticker:
            assert sticker.size == (512, 512)
            assert sticker.getpixel((180, 260)) == (255, 165, 0, 255)
            assert sticker.getpixel((255, 260)) == (0, 0, 0, 0)
            assert sticker.getpixel((330, 260)) == (0, 0, 128, 255)


def test_group_pack_rejects_members_cut_between_cells():
    image = fixture_grid()
    ImageDraw.Draw(image).ellipse((178, 48, 220, 84), fill='orange')
    with pytest.raises(ValueError, match='跨越九宫格'):
        group_grid_subjects(image, 128)

#!/usr/bin/env python3
from __future__ import annotations

import argparse
import gzip
import io
import json
import re
import shutil
import struct
import subprocess
import tempfile
import zlib
from dataclasses import dataclass
from pathlib import Path

from cri_cpk_tool import load_cpk, normalize_rows


CPK_KEY_HEX = "CF53BF9C3767AFB035544EB996AA2439265D40897ED01C3A6BA65DD5FD6C19A3"
CPK_IV_HEX = "C255FD73D830FAEFD5320854A2264414"
FARC_DT_KEY_HEX = "70726F6A6563745F646976612E62696E"
FARC_FT_KEY_HEX = "1372D57B6E9E31EBA239B83C1557C6BB"
USM_CHUNK_HEADER = struct.Struct(">4sIBBHBBBBIIII")
DDS_HEADER_STRUCT = struct.Struct("<4s31I")


@dataclass(frozen=True)
class AudioAssetSpec:
    archive_name: str
    archive_path: str
    output_name: str


@dataclass(frozen=True)
class ChartAssetSpec:
    archive_name: str
    archive_path: str
    output_name: str


@dataclass(frozen=True)
class ImageAssetSpec:
    archive_name: str
    archive_path: str
    output_name: str


@dataclass(frozen=True)
class VideoAssetSpec:
    archive_name: str
    archive_path: str
    audio_archive_name: str
    audio_archive_path: str
    output_name: str


@dataclass(frozen=True)
class SpriteOutputSpec:
    sprite_index: int
    output_name: str


@dataclass(frozen=True)
class SpriteAssetSpec:
    archive_name: str
    archive_path: str
    member_name: str
    outputs: tuple[SpriteOutputSpec, ...]


@dataclass(frozen=True)
class NamedSpriteOutputSpec:
    sprite_name: str
    output_name: str


@dataclass(frozen=True)
class NamedSpriteAssetSpec:
    archive_name: str
    archive_path: str
    member_name: str
    outputs: tuple[NamedSpriteOutputSpec, ...]


@dataclass(frozen=True)
class TextureOutputSpec:
    texture_index: int
    output_name: str


@dataclass(frozen=True)
class TextureSetAssetSpec:
    archive_name: str
    archive_path: str
    member_name: str
    outputs: tuple[TextureOutputSpec, ...]


@dataclass(frozen=True)
class TextMemberAssetSpec:
    archive_name: str
    archive_path: str
    member_name: str
    output_name: str


@dataclass(frozen=True)
class BinaryAssetSpec:
    archive_name: str
    archive_path: str
    output_name: str


AUDIO_SPECS = [
    AudioAssetSpec("diva_main.cpk", "rom_steam/rom/sound/song/pv_626.ogg", "pv_626.wav"),
    AudioAssetSpec("diva_main.cpk", "rom_steam/rom/sound/bgm/MEGA39sOP.ogg", "MEGA39sOP.wav"),
    AudioAssetSpec("diva_main.cpk", "rom_steam/rom/sound/bgm/SEGAlogo_Attack_White_Ver.4.ogg", "SEGAlogo_Attack_White_Ver.4.wav"),
    AudioAssetSpec("diva_main.cpk", "rom_steam/rom/sound/bgm/selector_ft_lp.ogg", "selector_ft_lp.wav"),
    AudioAssetSpec("diva_main.cpk", "rom_steam/rom/sound/bgm/result_ft_clear.ogg", "result_ft_clear.wav"),
    AudioAssetSpec("diva_main.cpk", "rom_steam/rom/sound/bgm/result_lp.ogg", "result_lp.wav"),
    AudioAssetSpec("diva_main.cpk", "rom_steam/rom/sound/bgm/jingle_ft_rank_up.ogg", "jingle_ft_rank_up.wav"),
    AudioAssetSpec("diva_main.cpk", "rom_steam/rom/sound/bgm/jingle_ft_rank_up_max.ogg", "jingle_ft_rank_up_max.wav"),
]

CHART_SPECS = [
    ChartAssetSpec("diva_main.cpk", "rom/script/pv_626_easy.dsc", "pv_626_easy.dsc"),
    ChartAssetSpec("diva_main.cpk", "rom/script/pv_626_normal.dsc", "pv_626_normal.dsc"),
    ChartAssetSpec("diva_main.cpk", "rom/script/pv_626_hard.dsc", "pv_626_hard.dsc"),
    ChartAssetSpec("diva_main.cpk", "rom/script/pv_626_extreme.dsc", "pv_626_extreme.dsc"),
]

IMAGE_SPECS = [
    ImageAssetSpec(
        "diva_main.cpk",
        "rom_ps4/rom/photo_print/stamp/pv/stamp_pv626_logo626_00.tga",
        "pv_626_logo.png",
    ),
    ImageAssetSpec(
        "diva_main.cpk",
        "rom_ps4/rom/photo_print/stamp/pv/stamp_pv626_logo626_00.tga",
        "pv_626_stamp.png",
    ),
    ImageAssetSpec(
        "diva_main.cpk",
        "rom_steam/rom/photo_print/stamp/module/stamp_md_sub_126_00.tga",
        "pv_626_module_portrait.png",
    ),
]

VIDEO_SPECS = [
    VideoAssetSpec(
        "diva_main.cpk",
        "rom_steam/rom/movie/MEGA39sOP.usm",
        "diva_main.cpk",
        "rom_steam/rom/sound/bgm/MEGA39sOP.ogg",
        "MEGA39sOP.mp4",
    ),
    VideoAssetSpec(
        "diva_main.cpk",
        "rom_steam/rom/movie/SEGAlogo_Attack_White_Ver.4.usm",
        "diva_main.cpk",
        "rom_steam/rom/sound/bgm/SEGAlogo_Attack_White_Ver.4.ogg",
        "SEGAlogo_Attack_White_Ver.4.mp4",
    ),
]

SPRITE_SPECS = [
    SpriteAssetSpec(
        "diva_main.cpk",
        "rom_switch/rom/2d/spr_sel_pv626.farc",
        "spr_sel_pv626.bin",
        (
            SpriteOutputSpec(0, "pv_626_select_bg.png"),
            SpriteOutputSpec(1, "pv_626_select_orbit.png"),
            SpriteOutputSpec(2, "pv_626_select_strip.png"),
        ),
    ),
]

TEXTURE_SET_SPECS = [
    TextureSetAssetSpec(
        "diva_main.cpk",
        "rom_ps4/rom/2d/spr_gam_pv626.farc",
        "spr_gam_pv626.bin",
        tuple(
            TextureOutputSpec(index, f"pv_626_gameplay_tex_{index:02d}.png")
            for index in range(9)
        ),
    ),
    TextureSetAssetSpec(
        "diva_main.cpk",
        "rom_ps4/rom/objset/stgpv626.farc",
        "stgpv626_tex.bin",
        tuple(
            TextureOutputSpec(index, f"pv_626_stage_tex_{index:02d}.png")
            for index in range(258)
        ),
    ),
    TextureSetAssetSpec(
        "diva_main.cpk",
        "rom_ps4/rom/objset/mikitm626.farc",
        "mikitm626_tex.bin",
        tuple(
            TextureOutputSpec(index, f"pv_626_item_tex_{index:02d}.png")
            for index in range(16)
        ),
    ),
    TextureSetAssetSpec(
        "diva_main.cpk",
        "rom_ps4/rom/objset/stgd2ns082.farc",
        "stgd2ns082_tex.bin",
        tuple(
            TextureOutputSpec(index, f"pv_626_chance_tex_{index:02d}.png")
            for index in range(28)
        ),
    ),
]

TEXT_MEMBER_SPECS = [
    TextMemberAssetSpec(
        "diva_main.cpk",
        "rom/auth_3d/CAMPV626.farc",
        "CAMPV626_BASE.a3da",
        "pv_626_camera_base.a3da",
    ),
    TextMemberAssetSpec(
        "diva_main.cpk",
        "rom_ps4/rom/objset/stgpv626.farc",
        "stgpv626_obj.bin",
        "pv_626_stage_obj.bin",
    ),
    TextMemberAssetSpec(
        "diva_main.cpk",
        "rom_ps4/rom/objset/mikitm626.farc",
        "mikitm626_obj.bin",
        "pv_626_item_obj.bin",
    ),
    TextMemberAssetSpec(
        "diva_main.cpk",
        "rom_ps4/rom/objset/stgd2ns082.farc",
        "stgd2ns082_obj.bin",
        "pv_626_chance_obj.bin",
    ),
    TextMemberAssetSpec(
        "diva_main.cpk",
        "rom_ps4/rom/objset/stgpv626s01.farc",
        "stgpv626s01_obj.bin",
        "pv_626_stage_section_01_obj.bin",
    ),
]

OPTIONAL_TEXT_MEMBER_SPECS = [
    TextMemberAssetSpec(
        "diva_main.cpk",
        "rom/auth_3d/EFFSTGPV626.farc",
        "STGPV626S01_EFF_001.a3da",
        "pv_626_stage_effect.a3da",
    ),
]

BINARY_SPECS = [
    BinaryAssetSpec(
        "diva_main.cpk",
        "rom/bone_data.bin",
        "bone_data.bin",
    ),
    BinaryAssetSpec(
        "diva_main.cpk",
        "rom_ps4/rom/2d/aet_gam_pv626.bin",
        "pv_626_gameplay_aet.bin",
    ),
    BinaryAssetSpec(
        "diva_main.cpk",
        "rom/light_param/light_pv626s01.txt",
        "pv_626_light_s01.txt",
    ),
    BinaryAssetSpec(
        "diva_main.cpk",
        "rom/light_param/glow_pv626s01.txt",
        "pv_626_glow_s01.txt",
    ),
    BinaryAssetSpec(
        "diva_main.cpk",
        "rom/light_param/light_d2ns082.txt",
        "pv_626_light_d2ns.txt",
    ),
    BinaryAssetSpec(
        "diva_main.cpk",
        "rom/light_param/glow_d2ns082.txt",
        "pv_626_glow_d2ns.txt",
    ),
    BinaryAssetSpec(
        "diva_main.cpk",
        "rom/light_param/fog_d2ns082.txt",
        "pv_626_fog_d2ns.txt",
    ),
    BinaryAssetSpec(
        "diva_main.cpk",
        "rom/stage_param/fog_ring_d2ns082.txt",
        "pv_626_fog_ring_d2ns.txt",
    ),
    BinaryAssetSpec(
        "diva_main.cpk",
        "rom/ibl/pv626s01.ibl",
        "pv_626_ibl_s01.ibl",
    ),
    BinaryAssetSpec(
        "diva_main.cpk",
        "rom/ibl/d2ns082.ibl",
        "pv_626_ibl_d2ns.ibl",
    ),
    BinaryAssetSpec(
        "diva_main.cpk",
        "rom/pv_expression/exp_PV626.bin",
        "pv_626_expression.bin",
    ),
]

ADDITIONAL_SPRITE_SPECS = [
    SpriteAssetSpec(
        "diva_main.cpk",
        "rom_switch/rom/2d/spr_sel_md626cmn.farc",
        "spr_sel_md626cmn.bin",
        (
            SpriteOutputSpec(0, "pv_626_select_module.png"),
        ),
    ),
    SpriteAssetSpec(
        "diva_main.cpk",
        "rom_switch/rom/2d/spr_cmnitm_thmb626.farc",
        "spr_cmnitm_thmb626.bin",
        (
            SpriteOutputSpec(0, "pv_626_thumb.png"),
        ),
    ),
]

GAMEPLAY_COMMON_SPRITE_NAMES = [
    "BUTTON_BATSU",
    "BUTTON_BATSU_SYNC",
    "BUTTON_MARU",
    "BUTTON_MARU_SYNC",
    "BUTTON_SANKAKU",
    "BUTTON_SANKAKU_SYNC",
    "BUTTON_SHIKAKU",
    "BUTTON_SHIKAKU_SYNC",
    "BUTTON_SDW_BATSU",
    "BUTTON_SDW_MARU",
    "BUTTON_SDW_SANKAKU",
    "BUTTON_SDW_SHIKAKU",
    "BUTTON_SDW_SLD_M03",
    "BUTTON_SDW_SLD_S04",
    "BUTTON_WHT_BATSU",
    "BUTTON_WHT_MARU",
    "BUTTON_WHT_SANKAKU",
    "BUTTON_WHT_SHIKAKU",
    "BUTTON_WHT_SLD_M03",
    "BUTTON_WHT_SLD_S04",
    "BUTTON_SLIDE20_L",
    "BUTTON_SLIDE20_L_SYNC",
    "BUTTON_SLIDE20_R",
    "BUTTON_SLIDE20_R_SYNC",
    "CHANCE_BASE",
    "CHANCE_NUM_00",
    "CHANCE_NUM_01",
    "CHANCE_NUM_02",
    "CHANCE_NUM_03",
    "CHANCE_NUM_04",
    "CHANCE_NUM_05",
    "CHANCE_NUM_06",
    "CHANCE_NUM_07",
    "CHANCE_NUM_08",
    "CHANCE_NUM_09",
    "CHANCE_NUM_PLUS",
    "CHANCE_RSLT_NUM_00",
    "CHANCE_RSLT_NUM_01",
    "CHANCE_RSLT_NUM_02",
    "CHANCE_RSLT_NUM_03",
    "CHANCE_RSLT_NUM_04",
    "CHANCE_RSLT_NUM_05",
    "CHANCE_RSLT_NUM_06",
    "CHANCE_RSLT_NUM_07",
    "CHANCE_RSLT_NUM_08",
    "CHANCE_RSLT_NUM_09",
    "CHANCE_TXT01",
    "CHANCE_TXT02",
    "CHANCE_TXT03",
    "CHANCE_TXT04_2",
    "CMB_NUM_00",
    "CMB_NUM_01",
    "CMB_NUM_02",
    "CMB_NUM_03",
    "CMB_NUM_04",
    "CMB_NUM_05",
    "CMB_NUM_06",
    "CMB_NUM_07",
    "CMB_NUM_08",
    "CMB_NUM_09",
    "ENE_BASE_BG_F",
    "ENE_BASE_BG_FT",
    "ENERGY_CLR_TXT",
    "ENERGY_NOCLR_TXT",
    "ENERGY_NUM_00",
    "ENERGY_NUM_01",
    "ENERGY_NUM_02",
    "ENERGY_NUM_03",
    "ENERGY_NUM_04",
    "ENERGY_NUM_05",
    "ENERGY_NUM_06",
    "ENERGY_NUM_07",
    "ENERGY_NUM_08",
    "ENERGY_NUM_09",
    "ENERGY_NUM_DOT",
    "ENERGY_NUM_PER",
    "FAIL_INFO_TXT_A",
    "FAIL_INFO_TXT_D",
    "FAIL_INFO_TXT_DT",
    "FAIL_INFO_TXT_E",
    "FAIL_INFO_TXT_F",
    "FAIL_INFO_TXT_I",
    "FAIL_INFO_TXT_L",
    "GAUGE_BAR_EDGE",
    "GAUGE_BAR_EDGE_BLUE",
    "GAUGE_BAR_EDGE_RED",
    "GAUGE_BAR_EDGE_SAFE",
    "GAUGE_BAR_MID",
    "GAUGE_BAR_MID_BLUE",
    "GAUGE_BAR_MID_RED",
    "GAUGE_BAR_MID_SAFE",
    "GAUGE_INSU_MID",
    "GAUGE_INSU_TXT",
    "GAUGE_SAFE_TXT",
    "LIFE_BONUS_NUM_00",
    "LIFE_BONUS_NUM_01",
    "LIFE_BONUS_NUM_02",
    "LIFE_BONUS_NUM_03",
    "LIFE_BONUS_NUM_04",
    "LIFE_BONUS_NUM_05",
    "LIFE_BONUS_NUM_06",
    "LIFE_BONUS_NUM_07",
    "LIFE_BONUS_NUM_08",
    "LIFE_BONUS_NUM_09",
    "LIFE_BONUS_TXT",
    "LIFE_INFO_BASE_LIFE_FT",
    "LIFE_SAFE_NUM_00",
    "LIFE_SAFE_NUM_01",
    "LIFE_SAFE_NUM_02",
    "LIFE_SAFE_NUM_03",
    "LIFE_SAFE_NUM_04",
    "LIFE_SAFE_NUM_05",
    "LIFE_SAFE_NUM_06",
    "LIFE_SAFE_NUM_07",
    "LIFE_SAFE_NUM_08",
    "LIFE_SAFE_NUM_09",
    "SCORE_NUM_00",
    "SCORE_NUM_01",
    "SCORE_NUM_02",
    "SCORE_NUM_03",
    "SCORE_NUM_04",
    "SCORE_NUM_05",
    "SCORE_NUM_06",
    "SCORE_NUM_07",
    "SCORE_NUM_08",
    "SCORE_NUM_09",
    "SLIDE_NUM_00",
    "SLIDE_NUM_01",
    "SLIDE_NUM_02",
    "SLIDE_NUM_03",
    "SLIDE_NUM_04",
    "SLIDE_NUM_05",
    "SLIDE_NUM_06",
    "SLIDE_NUM_07",
    "SLIDE_NUM_08",
    "SLIDE_NUM_09",
    "SLIDE_NUM_PLUS",
    "SUC_TXT_C",
    "SUC_TXT_E",
    "SUC_TXT_S",
    "SUC_TXT_U",
    "SYNC_INFO_BASE",
    "SYNC_INFO_BASE_M",
    "SYNC_NUM_00",
    "SYNC_NUM_01",
    "SYNC_NUM_02",
    "SYNC_NUM_03",
    "SYNC_NUM_04",
    "SYNC_NUM_05",
    "SYNC_NUM_06",
    "SYNC_NUM_07",
    "SYNC_NUM_08",
    "SYNC_NUM_09",
    "SYNC_NUM_PLUS",
    "TARGET_HAND",
    "TGT_BATSU",
    "TGT_BATSU_S",
    "TGT_MARU",
    "TGT_MARU_S",
    "TGT_SANKAKU",
    "TGT_SANKAKU_S",
    "TGT_SHIKAKU",
    "TGT_SHIKAKU_S",
    "TGT_SLIDE20",
    "TGT_SLIDE20_S",
    "TGT_SLIDE20B",
    "TGT_TXT01",
    "TGT_TXT02",
    "TXT_MAXSLIDE",
    "VALU_COOL01",
    "VALU_FINE01",
    "VALU_SAD",
    "VALU_SAFE",
    "VALU_WORST",
]

NAMED_SPRITE_SPECS = [
    NamedSpriteAssetSpec(
        "diva_main.cpk",
        "rom_ps4/rom/2d/spr_gam_cmn.farc",
        "spr_gam_cmn.bin",
        tuple(
            NamedSpriteOutputSpec(
                sprite_name=name,
                output_name=f"gam_cmn_{name.lower()}.png",
            )
            for name in GAMEPLAY_COMMON_SPRITE_NAMES
        ),
    ),
]

TEXTURE_FOURCC = {
    6: b"DXT1",
    9: b"DXT5",
    10: b"ATI1",
    11: b"ATI2",
}


class RuntimeAssetExtractor:
    def __init__(self, root: Path, output_dir: Path) -> None:
        self.root = root
        self.output_dir = output_dir
        self.game_root = root / "Hatsune Miku Project DIVA Mega Mix Plus"
        self.archive_cache: dict[str, list[dict[str, object | None]]] = {}
        self.farc_cache: dict[str, dict[str, bytes]] = {}

    def run(self) -> dict[str, object]:
        self.require_tool("openssl")
        self.require_tool("ffmpeg")
        self.output_dir.mkdir(parents=True, exist_ok=True)

        created: list[str] = []
        with tempfile.TemporaryDirectory(prefix="diva_native_assets_") as temp_dir_raw:
            temp_dir = Path(temp_dir_raw)

            for spec in AUDIO_SPECS:
                created.append(self.extract_audio(spec, temp_dir))

            for spec in CHART_SPECS:
                created.append(self.extract_chart(spec))

            for spec in IMAGE_SPECS:
                created.append(self.extract_image(spec, temp_dir))

            for spec in SPRITE_SPECS:
                created.extend(self.extract_sprite_assets(spec, temp_dir))

            for spec in ADDITIONAL_SPRITE_SPECS:
                created.extend(self.extract_sprite_assets(spec, temp_dir))

            for spec in NAMED_SPRITE_SPECS:
                created.extend(self.extract_named_sprite_assets(spec, temp_dir))

            for spec in TEXTURE_SET_SPECS:
                created.extend(self.extract_texture_set_assets(spec, temp_dir))

            for spec in BINARY_SPECS:
                created.append(self.extract_binary_asset(spec))

            for spec in TEXT_MEMBER_SPECS:
                created.append(self.extract_text_member_asset(spec, temp_dir))

            for spec in OPTIONAL_TEXT_MEMBER_SPECS:
                try:
                    created.append(self.extract_text_member_asset(spec, temp_dir))
                except FileNotFoundError:
                    pass

            created.extend(self.extract_weekender_pv_effect_assets(temp_dir))
            created.extend(self.extract_weekender_motion_assets(temp_dir))
            created.extend(self.ensure_weekender_camera_part_fallback(temp_dir))
            created.extend(self.ensure_weekender_stage_section_fallback(temp_dir))
            try:
                created.append(self.write_weekender_hair_osage_manifest(temp_dir))
            except FileNotFoundError:
                pass

            for spec in VIDEO_SPECS:
                created.append(self.extract_video(spec, temp_dir))

        created.append(self.write_weekender_pv_scene_manifest())

        summary = {
            "outputDirectory": str(self.output_dir),
            "generatedFiles": created,
        }
        summary_path = self.output_dir / "extraction-summary.json"
        summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        return summary

    def extract_audio(self, spec: AudioAssetSpec, temp_dir: Path) -> str:
        encrypted = temp_dir / f"{spec.output_name}.enc"
        decrypted_ogg = temp_dir / f"{spec.output_name}.ogg"
        output_path = self.output_dir / spec.output_name
        if output_path.exists() and output_path.stat().st_size > 0:
            return output_path.name
        self.decrypt_entry(spec.archive_name, spec.archive_path, encrypted, decrypted_ogg)
        self.run_command(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-i",
                str(decrypted_ogg),
                "-vn",
                "-acodec",
                "pcm_s16le",
                str(output_path),
            ]
        )
        return output_path.name

    def extract_chart(self, spec: ChartAssetSpec) -> str:
        output_path = self.output_dir / spec.output_name
        if output_path.exists() and output_path.stat().st_size > 0:
            return output_path.name
        with tempfile.TemporaryDirectory(prefix="diva_native_chart_") as temp_dir_raw:
            temp_dir = Path(temp_dir_raw)
            encrypted = temp_dir / f"{spec.output_name}.enc"
            self.decrypt_entry(spec.archive_name, spec.archive_path, encrypted, output_path)
        return output_path.name

    def extract_image(self, spec: ImageAssetSpec, temp_dir: Path) -> str:
        encrypted = temp_dir / f"{spec.output_name}.enc"
        decrypted_tga = temp_dir / f"{spec.output_name}.tga"
        output_path = self.output_dir / spec.output_name
        if output_path.exists() and output_path.stat().st_size > 0:
            return output_path.name
        self.decrypt_entry(spec.archive_name, spec.archive_path, encrypted, decrypted_tga)
        self.run_command(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-i",
                str(decrypted_tga),
                str(output_path),
            ]
        )
        return output_path.name

    def extract_video(self, spec: VideoAssetSpec, temp_dir: Path) -> str:
        encrypted = temp_dir / f"{spec.output_name}.enc"
        decrypted_usm = temp_dir / f"{spec.output_name}.usm"
        decrypted_ogg = temp_dir / f"{spec.output_name}.ogg"
        ivf_path = temp_dir / f"{spec.output_name}.ivf"
        output_path = self.output_dir / spec.output_name
        if output_path.exists() and output_path.stat().st_size > 0:
            return output_path.name

        self.decrypt_entry(spec.archive_name, spec.archive_path, encrypted, decrypted_usm)
        self.decrypt_entry(spec.audio_archive_name, spec.audio_archive_path, encrypted.with_suffix(".audio.enc"), decrypted_ogg)
        self.extract_usm_video_stream(decrypted_usm, ivf_path)
        self.run_command(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-i",
                str(ivf_path),
                "-i",
                str(decrypted_ogg),
                "-shortest",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "18",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-movflags",
                "+faststart",
                str(output_path),
            ]
        )
        return output_path.name

    def extract_sprite_assets(self, spec: SpriteAssetSpec, temp_dir: Path) -> list[str]:
        output_paths = [self.output_dir / output.output_name for output in spec.outputs]
        if all(path.exists() and path.stat().st_size > 0 for path in output_paths):
            return [path.name for path in output_paths]

        member_data = self.read_farc_member(spec.archive_name, spec.archive_path, spec.member_name, temp_dir)
        if member_data is None:
            raise FileNotFoundError(f"sprite member not found: {spec.archive_path}:{spec.member_name}")

        sprites = self.parse_sprite_set(member_data)
        textures_by_index: dict[int, Path] = {}

        generated: list[str] = []
        for output in spec.outputs:
            output_path = self.output_dir / output.output_name
            if output_path.exists() and output_path.stat().st_size > 0:
                generated.append(output_path.name)
                continue

            sprite = sprites["sprites"][output.sprite_index]
            texture_index = int(sprite["texture_index"])
            source_png = textures_by_index.get(texture_index)
            if source_png is None:
                texture = sprites["textures"][texture_index]
                source_png = temp_dir / f"{spec.member_name}.texture_{texture_index:02d}.png"
                self.export_texture_png(texture, source_png)
                textures_by_index[texture_index] = source_png

            width = int(sprite["crop_width"])
            height = int(sprite["crop_height"])
            left = int(sprite["crop_left"])
            top = int(sprite["crop_top"])
            self.run_command(
                [
                    "ffmpeg",
                    "-y",
                    "-loglevel",
                    "error",
                    "-i",
                    str(source_png),
                    "-vf",
                    f"crop={width}:{height}:{left}:{top}",
                    str(output_path),
                ]
            )
            generated.append(output_path.name)

        return generated

    def extract_texture_set_assets(self, spec: TextureSetAssetSpec, temp_dir: Path) -> list[str]:
        output_paths = [self.output_dir / output.output_name for output in spec.outputs]
        if all(path.exists() and path.stat().st_size > 0 for path in output_paths):
            return [path.name for path in output_paths]

        member_data = self.read_farc_member(spec.archive_name, spec.archive_path, spec.member_name, temp_dir)
        if member_data is None:
            raise FileNotFoundError(f"texture member not found: {spec.archive_path}:{spec.member_name}")

        try:
            textures = self.parse_texture_set(member_data, 0)
        except ValueError:
            textures = self.parse_sprite_set(member_data)["textures"]
        generated: list[str] = []
        for output in spec.outputs:
            output_path = self.output_dir / output.output_name
            if output_path.exists() and output_path.stat().st_size > 0:
                generated.append(output_path.name)
                continue
            texture = textures[output.texture_index]
            self.export_texture_png(texture, output_path)
            generated.append(output_path.name)
        return generated

    def extract_named_sprite_assets(self, spec: NamedSpriteAssetSpec, temp_dir: Path) -> list[str]:
        output_paths = [self.output_dir / output.output_name for output in spec.outputs]
        if all(path.exists() and path.stat().st_size > 0 for path in output_paths):
            return [path.name for path in output_paths]

        member_data = self.read_farc_member(spec.archive_name, spec.archive_path, spec.member_name, temp_dir)
        if member_data is None:
            raise FileNotFoundError(f"named sprite member not found: {spec.archive_path}:{spec.member_name}")

        sprites = self.parse_sprite_set(member_data)
        named_sprites = {
            str(sprite.get("name", "")).upper(): sprite
            for sprite in sprites["sprites"]
            if sprite.get("name")
        }
        textures_by_index: dict[int, Path] = {}
        generated: list[str] = []

        for output in spec.outputs:
            output_path = self.output_dir / output.output_name
            if output_path.exists() and output_path.stat().st_size > 0:
                generated.append(output_path.name)
                continue

            sprite = named_sprites.get(output.sprite_name.upper())
            if sprite is None:
                raise KeyError(f"sprite name not found in {spec.member_name}: {output.sprite_name}")

            texture_index = int(sprite["texture_index"])
            source_png = textures_by_index.get(texture_index)
            if source_png is None:
                texture = sprites["textures"][texture_index]
                source_png = temp_dir / f"{spec.member_name}.named_texture_{texture_index:02d}.png"
                self.export_texture_png(texture, source_png)
                textures_by_index[texture_index] = source_png

            width = int(sprite["crop_width"])
            height = int(sprite["crop_height"])
            left = int(sprite["crop_left"])
            top = int(sprite["crop_top"])
            self.run_command(
                [
                    "ffmpeg",
                    "-y",
                    "-loglevel",
                    "error",
                    "-i",
                    str(source_png),
                    "-vf",
                    f"crop={width}:{height}:{left}:{top}",
                    str(output_path),
                ]
            )
            generated.append(output_path.name)

        return generated

    def extract_text_member_asset(self, spec: TextMemberAssetSpec, temp_dir: Path) -> str:
        output_path = self.output_dir / spec.output_name
        if output_path.exists() and output_path.stat().st_size > 0:
            return output_path.name

        member_data = self.read_farc_member(spec.archive_name, spec.archive_path, spec.member_name, temp_dir)
        if member_data is None:
            raise FileNotFoundError(f"text member not found: {spec.archive_path}:{spec.member_name}")
        output_path.write_bytes(member_data)
        return output_path.name

    def extract_binary_asset(self, spec: BinaryAssetSpec) -> str:
        output_path = self.output_dir / spec.output_name
        if output_path.exists() and output_path.stat().st_size > 0:
            return output_path.name
        with tempfile.TemporaryDirectory(prefix="diva_native_binary_") as temp_dir_raw:
            temp_dir = Path(temp_dir_raw)
            encrypted = temp_dir / f"{spec.output_name}.enc"
            self.decrypt_entry(spec.archive_name, spec.archive_path, encrypted, output_path)
        return output_path.name

    def extract_weekender_pv_effect_assets(self, temp_dir: Path) -> list[str]:
        archive_name = "diva_main.cpk"
        archive_path = "rom/auth_3d/EFFSTGPV626.farc"
        decrypted_farc = temp_dir / archive_path.replace("/", "_")
        encrypted_farc = decrypted_farc.with_suffix(".enc")
        self.decrypt_entry(archive_name, archive_path, encrypted_farc, decrypted_farc)
        entries = self.read_farc_entries(decrypted_farc)

        resolved_payloads: dict[str, bytes] = {}
        fallback_index = 1
        for member_name, payload in entries.items():
            segments = self.split_embedded_a3da_payloads(payload)
            if not segments and b"#A3DA" not in payload and b"object." not in payload:
                continue
            if not segments:
                segments = [payload.rstrip(b"\0")]

            for segment in segments:
                resolved_name = self.resolve_weekender_pv_effect_name(segment, member_name, fallback_index)
                existing_payload = resolved_payloads.get(resolved_name)
                if existing_payload is None or len(segment) > len(existing_payload):
                    resolved_payloads[resolved_name] = segment
                fallback_index += 1

        generated: list[str] = []
        for resolved_name, payload in sorted(resolved_payloads.items()):
            output_path = self.output_dir / resolved_name
            normalized_payload = payload.rstrip(b"\0")
            if output_path.exists():
                try:
                    if output_path.read_bytes() == normalized_payload:
                        generated.append(output_path.name)
                        continue
                except OSError:
                    pass
            output_path.write_bytes(normalized_payload)
            generated.append(output_path.name)

        expected_names = set(resolved_payloads.keys())
        for stale_path in self.output_dir.glob("pv_626_pv_effect_*.a3da"):
            if stale_path.name in expected_names:
                continue
            try:
                stale_path.unlink()
            except OSError:
                pass

        return generated

    def extract_weekender_motion_assets(self, temp_dir: Path) -> list[str]:
        generated: list[str] = []

        motion_header_output = self.output_dir / "pv_626_mothead.bin"
        if not motion_header_output.exists() or motion_header_output.stat().st_size == 0:
            encrypted = temp_dir / "pv_626_mothead.bin.enc"
            self.decrypt_entry("diva_main.cpk", "rom/rob/mothead_PV626.bin", encrypted, motion_header_output)
        generated.append(motion_header_output.name)

        motion_payload_output = self.output_dir / "pv_626_motion.bin"
        if not motion_payload_output.exists() or motion_payload_output.stat().st_size == 0:
            member_data = self.read_farc_member("diva_main.cpk", "rom/rob/mot_PV626.farc", "mot_PV626.bin", temp_dir)
            if member_data is None:
                raise FileNotFoundError("motion member not found: rom/rob/mot_PV626.farc:mot_PV626.bin")
            motion_payload_output.write_bytes(member_data)
        generated.append(motion_payload_output.name)

        generated.append(
            self.write_weekender_motion_manifest(
                motion_header_output.read_bytes(),
                motion_payload_output.read_bytes()
            )
        )
        return generated

    def ensure_weekender_stage_section_fallback(self, temp_dir: Path) -> list[str]:
        generated: list[str] = []
        expected_sections = self.extract_weekender_stage_sections_from_stage_data("626", temp_dir)
        if not expected_sections:
            return generated

        existing_section_paths = {
            self.section_code_from_stage_section_filename(path.name): path
            for path in sorted(self.output_dir.glob("pv_626_stage_section_*_obj.bin"))
            if self.section_code_from_stage_section_filename(path.name) is not None
        }

        if not existing_section_paths:
            return generated

        if "01" not in existing_section_paths:
            source = sorted(existing_section_paths.values())[0]
        else:
            source = existing_section_paths["01"]

        for section_code in expected_sections:
            output_path = self.output_dir / f"pv_626_stage_section_{section_code}_obj.bin"
            if output_path.exists() and output_path.stat().st_size > 0:
                generated.append(output_path.name)
                continue
            if section_code not in existing_section_paths:
                output_path.write_bytes(source.read_bytes())
                generated.append(output_path.name)

        return generated

    def ensure_weekender_camera_part_fallback(self, temp_dir: Path) -> list[str]:
        generated: list[str] = []
        existing_parts = sorted(self.output_dir.glob("pv_626_camera_parts_*.a3da"))
        if existing_parts:
            return generated

        base_path = self.output_dir / "pv_626_camera_base.a3da"
        if not base_path.exists() or base_path.stat().st_size == 0:
            return generated

        fallback_path = self.output_dir / "pv_626_camera_parts_01.a3da"
        if not fallback_path.exists() or fallback_path.stat().st_size == 0:
            fallback_path.write_bytes(base_path.read_bytes())
        generated.append(fallback_path.name)
        return generated

    def section_code_from_stage_section_filename(self, filename: str) -> str | None:
        match = re.fullmatch(r"pv_626_stage_section_(\d{2})_obj\.bin", filename)
        if match is None:
            return None
        return match.group(1)

    def extract_weekender_stage_sections_from_stage_data(self, song_id: str, temp_dir: Path) -> list[str]:
        archive_name = "diva_main.cpk"
        archive_path = "rom_steam/rom/stage_data.bin"
        decrypted_farc = temp_dir / f"{archive_name}_{archive_path.replace('/', '_')}"
        if decrypted_farc.exists():
            return self.parse_weekender_stage_sections_from_payload(decrypted_farc.read_bytes())
        encrypted_farc = decrypted_farc.with_suffix(".enc")
        self.decrypt_entry(archive_name, archive_path, encrypted_farc, decrypted_farc)
        payload = decrypted_farc.read_bytes()
        return self.parse_weekender_stage_sections_from_payload(payload)

    def parse_weekender_stage_sections_from_payload(self, payload: bytes) -> list[str]:
        text_candidates: list[str] = []
        for codec in ("utf-16", "utf-16le", "utf-16be", "utf-8"):
            try:
                text_candidates.append(payload.decode(codec, errors="ignore"))
            except Exception:
                continue
        text_candidates.append(payload.decode("latin1", errors="ignore").replace("\x00", ""))

        pattern = re.compile(rf"STGPV626S(\d{{2}})", re.IGNORECASE)
        sections = set()
        for text in text_candidates:
            sections.update(section_code for section_code in pattern.findall(text))
        return sorted(sections)

    def split_embedded_a3da_payloads(self, payload: bytes) -> list[bytes]:
        marker_positions = [match.start() for match in re.finditer(br"#A3DA", payload)]
        if not marker_positions:
            return []

        segments: list[bytes] = []
        for index, start in enumerate(marker_positions):
            end = marker_positions[index + 1] if index + 1 < len(marker_positions) else len(payload)
            segment = payload[start:end].rstrip(b"\0")
            if b"_.file_name=" not in segment[:4096] and b"object." not in segment:
                continue
            segments.append(segment)
        return segments

    def resolve_weekender_pv_effect_name(self, payload: bytes, member_name: str, fallback_index: int) -> str:
        text = payload.decode("utf-8", errors="replace")
        embedded_name = None
        for raw_line in text.splitlines():
            if raw_line.startswith("_.file_name="):
                embedded_name = raw_line.split("=", 1)[1].strip()
                break

        candidate = (embedded_name or member_name or "").strip()
        if candidate:
            stem = Path(candidate).stem.lower()
            sanitized = "".join(char if char.isalnum() else "_" for char in stem).strip("_")
            if sanitized:
                prefix = "pv_626_pv_effect_"
                if sanitized.startswith(prefix):
                    return f"{sanitized}.a3da"
                return f"{prefix}{sanitized}.a3da"
        return f"pv_626_pv_effect_extra_{fallback_index:02d}.a3da"

    def write_weekender_pv_scene_manifest(self) -> str:
        output_path = self.output_dir / "pv_626_pv_scene_manifest.json"
        manifest = {
            "songID": "626",
            "presentationMode": "auth3d-stage-scene",
            "audio": self.existing_output_name("pv_626.wav"),
            "songStamp": self.existing_output_name("pv_626_stamp.png"),
            "cameraScript": self.existing_output_name("pv_626_camera_base.a3da"),
            "cameraParts": sorted(path.name for path in self.output_dir.glob("pv_626_camera_parts_*.a3da")),
            "gameplayAET": self.existing_output_name("pv_626_gameplay_aet.bin"),
            "motionManifest": self.existing_output_name("pv_626_motion_manifest.json"),
            "motionHeader": self.existing_output_name("pv_626_mothead.bin"),
            "motionBinary": self.existing_output_name("pv_626_motion.bin"),
            "baseLight": self.existing_output_name("pv_626_light_d2ns.txt"),
            "sectionLights": sorted(path.name for path in self.output_dir.glob("pv_626_light_s*.txt")),
            "baseGlow": self.existing_output_name("pv_626_glow_d2ns.txt"),
            "sectionGlows": sorted(path.name for path in self.output_dir.glob("pv_626_glow_s*.txt")),
            "baseFog": self.existing_output_name("pv_626_fog_d2ns.txt"),
            "sectionFogs": sorted(path.name for path in self.output_dir.glob("pv_626_fog_s*.txt")),
            "fogRing": self.existing_output_name("pv_626_fog_ring_d2ns.txt"),
            "baseIBL": self.existing_output_name("pv_626_ibl_d2ns.ibl"),
            "sectionIBLs": sorted(path.name for path in self.output_dir.glob("pv_626_ibl_s*.ibl")),
            "stageObject": self.existing_output_name("pv_626_stage_obj.bin"),
            "stageSections": sorted(path.name for path in self.output_dir.glob("pv_626_stage_section_*_obj.bin")),
            "stageEffect": self.existing_output_name("pv_626_stage_effect.a3da"),
            "pvEffects": sorted(path.name for path in self.output_dir.glob("pv_626_pv_effect_*.a3da")),
            "itemObject": self.existing_output_name("pv_626_item_obj.bin"),
            "itemTextures": sorted(path.name for path in self.output_dir.glob("pv_626_item_tex_*.png")),
            "hairOsageManifest": self.existing_output_name("pv_626_hair_osage_manifest.json"),
            "chanceObject": self.existing_output_name("pv_626_chance_obj.bin"),
            "chanceTextures": sorted(path.name for path in self.output_dir.glob("pv_626_chance_tex_*.png")),
            "stageTextures": sorted(path.name for path in self.output_dir.glob("pv_626_stage_tex_*.png")),
        }
        serialized = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
        if output_path.exists():
            try:
                if output_path.read_text(encoding="utf-8") == serialized:
                    return output_path.name
            except OSError:
                pass
        output_path.write_text(serialized, encoding="utf-8")
        return output_path.name

    def write_weekender_hair_osage_manifest(self, temp_dir: Path) -> str:
        output_path = self.output_dir / "pv_626_hair_osage_manifest.json"
        archive_name = "diva_dlc00.cpk"
        archive_path = "rom_steam_dlc/rom/osage_play_data/mikitm626_atam_atama_126__divskn.farc"

        decrypted_farc = temp_dir / archive_path.replace("/", "_")
        encrypted_farc = decrypted_farc.with_suffix(".enc")
        self.decrypt_entry(archive_name, archive_path, encrypted_farc, decrypted_farc)
        entries = self.read_farc_entries(decrypted_farc)
        manifest = {
            "songID": "626",
            "archive": archive_path,
            "memberCount": len(entries),
            "members": [
                {
                    "name": name,
                    "decodedSize": len(payload),
                }
                for name, payload in sorted(entries.items())
            ],
        }
        serialized = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
        if output_path.exists():
            try:
                if output_path.read_text(encoding="utf-8") == serialized:
                    return output_path.name
            except OSError:
                pass
        output_path.write_text(serialized, encoding="utf-8")
        return output_path.name

    def write_weekender_motion_manifest(self, motion_header: bytes, motion_payload: bytes) -> str:
        output_path = self.output_dir / "pv_626_motion_manifest.json"
        clips = self.build_weekender_motion_clip_descriptors(motion_payload)

        header_descriptor_count = struct.unpack_from("<I", motion_header, 32)[0] if len(motion_header) >= 36 else 0
        header_meta_offset = struct.unpack_from("<I", motion_header, 36)[0] if len(motion_header) >= 40 else 0
        header_pose_group_count = struct.unpack_from("<I", motion_header, 64)[0] if len(motion_header) >= 68 else 0
        pose_palette: list[int] = []
        if len(motion_header) >= 80:
            palette_end = min(len(motion_header), 80 + max(0, header_pose_group_count) * 8)
            for offset in range(80, palette_end, 8):
                pose_palette.append(struct.unpack_from("<I", motion_header, offset)[0])

        manifest = {
            "songID": "626",
            "presentationMode": "rob-motion-slice",
            "motionHeader": self.existing_output_name("pv_626_mothead.bin"),
            "motionBinary": self.existing_output_name("pv_626_motion.bin"),
            "descriptorCount": header_descriptor_count,
            "metaOffset": header_meta_offset,
            "poseGroupCount": header_pose_group_count,
            "posePalette": pose_palette[: min(16, len(pose_palette))],
            "clipCount": len(clips),
            "clips": clips,
        }
        serialized = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
        if output_path.exists():
            try:
                if output_path.read_text(encoding="utf-8") == serialized:
                    return output_path.name
            except OSError:
                pass
        output_path.write_text(serialized, encoding="utf-8")
        return output_path.name

    def build_weekender_motion_clip_descriptors(self, motion_payload: bytes) -> list[dict[str, object]]:
        if len(motion_payload) < 16:
            return []

        header_size = min(struct.unpack_from("<I", motion_payload, 0)[0], len(motion_payload))
        raw_groups: list[tuple[int, int, int, int]] = []
        for offset in range(0, header_size, 16):
            group = struct.unpack_from("<4I", motion_payload, offset)
            if group == (0, 0, 0, 0):
                continue
            raw_groups.append(group)

        if not raw_groups:
            return []

        max_curve_payload = 1
        for index, group in enumerate(raw_groups):
            max_curve_payload = max(max_curve_payload, max(0, group[3] - group[2]))

        descriptors: list[dict[str, object]] = []
        for index, group in enumerate(raw_groups):
            next_start = raw_groups[index + 1][0] if index + 1 < len(raw_groups) else len(motion_payload)
            block_offsets = [group[0], group[1], group[2], group[3], next_start]
            if any(block_offsets[idx] > block_offsets[idx + 1] for idx in range(4)):
                continue

            block0 = motion_payload[block_offsets[0]:block_offsets[1]]
            block1 = motion_payload[block_offsets[1]:block_offsets[2]]
            block2 = motion_payload[block_offsets[2]:block_offsets[3]]
            block3 = motion_payload[block_offsets[3]:block_offsets[4]]

            curve_hint_count = struct.unpack_from("<I", block2, 0)[0] if len(block2) >= 4 else 0
            binding_count = len(block3) // 2
            metadata_count = len(block1) // 4
            control_word = struct.unpack_from("<I", block0, 0)[0] if len(block0) >= 4 else 0
            header_seed = zlib.crc32(block0 + block1) & 0xFFFFFFFF
            curve_seed = zlib.crc32(block2) & 0xFFFFFFFF
            binding_seed = zlib.crc32(block3) & 0xFFFFFFFF

            energy = min(
                1.0,
                0.18
                + (len(block2) / max_curve_payload) * 0.62
                + min(curve_hint_count, 512) / 2048.0
            )
            descriptor = {
                "index": index,
                "controlWordHex": f"0x{control_word:08X}",
                "curveHintCount": curve_hint_count,
                "metadataCount": metadata_count,
                "bindingCount": binding_count,
                "curvePayloadSize": len(block2),
                "bindingPayloadSize": len(block3),
                "energy": round(energy, 6),
                "sway": round(self.signed_unit16_from_seed(curve_seed, 0) * 0.92, 6),
                "lift": round(
                    0.14
                    + self.unit16_from_seed(binding_seed ^ header_seed, 6) * 0.28
                    + self.unit16_from_seed(curve_seed, 14) * 0.42,
                    6,
                ),
                "tiltDegrees": round(self.signed_unit16_from_seed(curve_seed, 10) * 16.0, 6),
                "focus": round(self.signed_unit16_from_seed(header_seed, 4) * 0.82, 6),
                "stride": round(
                    0.38
                    + self.unit16_from_seed(curve_seed ^ binding_seed, 12) * 0.34
                    + self.unit16_from_seed(header_seed, 20) * 0.18,
                    6,
                ),
                "trail": round(0.12 + self.unit16_from_seed(curve_seed, 16) * 0.7, 6),
                "pulse": round(0.16 + self.unit16_from_seed(header_seed, 8) * 0.74, 6),
                "layerSplit": round(
                    0.18
                    + self.unit16_from_seed(header_seed ^ curve_seed, 2) * 0.32
                    + self.unit16_from_seed(binding_seed, 2) * 0.18,
                    6,
                ),
                "seedHex": f"{curve_seed:08X}",
            }
            descriptors.append(descriptor)

        return descriptors

    def unit_from_seed(self, seed: int, shift: int) -> float:
        return ((seed >> shift) & 0xFF) / 255.0

    def signed_unit_from_seed(self, seed: int, shift: int) -> float:
        return self.unit_from_seed(seed, shift) * 2.0 - 1.0

    def unit16_from_seed(self, seed: int, shift: int) -> float:
        return ((seed >> shift) & 0xFFFF) / 65535.0

    def signed_unit16_from_seed(self, seed: int, shift: int) -> float:
        return self.unit16_from_seed(seed, shift) * 2.0 - 1.0

    def existing_output_name(self, name: str) -> str | None:
        path = self.output_dir / name
        return path.name if path.exists() and path.stat().st_size > 0 else None

    def read_farc_member(self, archive_name: str, archive_path: str, member_name: str, temp_dir: Path) -> bytes | None:
        decrypted_farc = temp_dir / archive_path.replace("/", "_")
        encrypted_farc = decrypted_farc.with_suffix(".enc")
        self.decrypt_entry(archive_name, archive_path, encrypted_farc, decrypted_farc)
        farc_entries = self.read_farc_entries(decrypted_farc)
        return farc_entries.get(member_name)

    def decrypt_entry(self, archive_name: str, archive_path: str, encrypted_path: Path, output_path: Path) -> None:
        encrypted_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        encrypted_path.write_bytes(self.read_entry_bytes(archive_name, archive_path))
        self.run_command(
            [
                "openssl",
                "enc",
                "-aes-256-cbc",
                "-d",
                "-nopad",
                "-nosalt",
                "-K",
                CPK_KEY_HEX,
                "-iv",
                CPK_IV_HEX,
                "-in",
                str(encrypted_path),
                "-out",
                str(output_path),
            ]
        )

    def read_entry_bytes(self, archive_name: str, archive_path: str) -> bytes:
        archive_path_on_disk = self.game_root / archive_name
        rows = self.load_archive_rows(archive_name)
        row = next((item for item in rows if item["FullPath"] == archive_path), None)
        if row is None:
            raise FileNotFoundError(f"archive entry not found: {archive_name}:{archive_path}")
        file_offset = int(row["ResolvedFileOffset"] or 0)
        file_size = int(row["FileSize"] or 0)
        with archive_path_on_disk.open("rb") as handle:
            handle.seek(file_offset)
            payload = handle.read(file_size)
        if len(payload) != file_size:
            raise ValueError(f"short read for {archive_name}:{archive_path}")
        return payload

    def load_archive_rows(self, archive_name: str) -> list[dict[str, object | None]]:
        if archive_name in self.archive_cache:
            return self.archive_cache[archive_name]
        archive_path = self.game_root / archive_name
        header, rows = load_cpk(archive_path)
        normalized_rows = normalize_rows(rows, header=header, archive_size=archive_path.stat().st_size)
        self.archive_cache[archive_name] = normalized_rows
        return normalized_rows

    def extract_usm_video_stream(self, usm_path: Path, output_ivf_path: Path) -> None:
        output_ivf_path.parent.mkdir(parents=True, exist_ok=True)
        with usm_path.open("rb") as handle:
            first_header = handle.read(USM_CHUNK_HEADER.size)
            if len(first_header) != USM_CHUNK_HEADER.size:
                raise ValueError(f"incomplete USM header: {usm_path}")
            chunk_type, chunk_size, _unk08, _offset, _padding, _chno, _unk0d, _unk0e, _kind, _frame_time, _frame_rate, _unk18, _unk1c = USM_CHUNK_HEADER.unpack(first_header)
            if chunk_type != b"CRID":
                raise ValueError(f"unexpected USM chunk type {chunk_type!r} for {usm_path}")
            handle.seek(chunk_size - 0x18, 1)

            ivf_data = bytearray()
            while True:
                raw_header = handle.read(USM_CHUNK_HEADER.size)
                if len(raw_header) < USM_CHUNK_HEADER.size:
                    break
                header = USM_CHUNK_HEADER.unpack(raw_header)
                chunk_type, chunk_size, _unk08, offset, padding, channel_no, _unk0d, _unk0e, chunk_kind, _frame_time, _frame_rate, _unk18, _unk1c = header
                chunk_payload_size = chunk_size - 0x18
                payload = handle.read(chunk_payload_size)
                if len(payload) != chunk_payload_size:
                    break
                if chunk_type != b"@SFV" or chunk_kind != 0 or channel_no != 0:
                    continue
                data_offset = max(0, offset - 0x18)
                chunk_data = bytearray(payload[data_offset:])
                if padding:
                    chunk_data = chunk_data[:-padding]
                ivf_data.extend(chunk_data)

        if not ivf_data:
            raise ValueError(f"video stream not found in {usm_path}")
        output_ivf_path.write_bytes(ivf_data)

    def read_farc_entries(self, farc_path: Path) -> dict[str, bytes]:
        cache_key = str(farc_path.resolve())
        if cache_key in self.farc_cache:
            return self.farc_cache[cache_key]

        payload = farc_path.read_bytes()
        if len(payload) < 8:
            raise ValueError(f"FARC payload too short: {farc_path}")

        signature = payload[:4].decode("ascii", errors="strict")
        header_size = self.u32be(payload, 4) + 0x08
        cursor = 8
        entries: list[tuple[str, int, int, int, bool, bool, bool]] = []

        if signature == "FArc":
            cursor += 4  # alignment
            while cursor < header_size:
                name, cursor = self.read_c_string(payload, cursor, header_size)
                offset = self.u32be(payload, cursor)
                unpacked_size = self.u32be(payload, cursor + 4)
                cursor += 8
                entries.append((name, offset, unpacked_size, unpacked_size, False, False, False))

        elif signature == "FArC":
            cursor += 4  # alignment
            while cursor < header_size:
                name, cursor = self.read_c_string(payload, cursor, header_size)
                offset = self.u32be(payload, cursor)
                compressed_size = self.u32be(payload, cursor + 4)
                unpacked_size = self.u32be(payload, cursor + 8)
                cursor += 12
                is_compressed = unpacked_size != 0
                if not is_compressed:
                    unpacked_size = compressed_size
                entries.append((name, offset, compressed_size, unpacked_size, is_compressed, False, False))

        elif signature == "FARC":
            flags = self.u32be(payload, cursor)
            cursor += 4
            cursor += 4  # outer padding
            alignment = self.u32be(payload, cursor)
            cursor += 4
            is_compressed = (flags & 0x02) != 0
            is_encrypted = (flags & 0x04) != 0
            is_future_tone = is_encrypted and (alignment & (alignment - 1)) != 0
            if is_future_tone:
                inner_header = self.decrypt_future_tone_header(payload, header_size)
                inner_header_size = self.u32be(inner_header, 0)
                _inner_alignment = self.u32be(inner_header, 4)
                entry_count = self.u32be(inner_header, 8)
                entry_size = self.u32be(inner_header, 12)
                entry_padding = max(0, entry_size - 0x10)
                cursor = inner_header_size
                for _ in range(entry_count):
                    name, cursor = self.read_c_string(inner_header, cursor, len(inner_header))
                    offset = self.u32be(inner_header, cursor)
                    compressed_size = self.u32be(inner_header, cursor + 4)
                    unpacked_size = self.u32be(inner_header, cursor + 8)
                    flags = self.u32be(inner_header, cursor + 12)
                    cursor += 16 + entry_padding
                    entries.append(
                        (
                            name,
                            offset,
                            compressed_size,
                            unpacked_size,
                            (flags & 0x02) != 0,
                            (flags & 0x04) != 0,
                            True,
                        )
                    )
            else:
                entry_padding = self.u32be(payload, cursor)
                header_padding = self.u32be(payload, cursor + 4)
                cursor += 8
                if cursor < len(payload):
                    first_name_byte = payload[cursor]
                    if first_name_byte == 0 or first_name_byte < 0x20 or first_name_byte > 0x7E:
                        if cursor + 4 < len(payload):
                            next_name_byte = payload[cursor + 4]
                            if next_name_byte >= 0x20 and next_name_byte <= 0x7E:
                                cursor += 4
                                first_name_byte = next_name_byte
                        if first_name_byte == 0 or first_name_byte < 0x20 or first_name_byte > 0x7E:
                            cursor += header_padding

                while cursor < header_size:
                    name, cursor = self.read_c_string(payload, cursor, header_size)
                    if not name:
                        break
                    offset = self.u32be(payload, cursor)
                    compressed_size = self.u32be(payload, cursor + 4)
                    unpacked_size = self.u32be(payload, cursor + 8)
                    entry_flags = 0
                    cursor += 12
                    if entry_padding > 0:
                        entry_flags = self.u32be(payload, cursor)
                        cursor += entry_padding * 4
                    entry_is_compressed = is_compressed and compressed_size != unpacked_size
                    entry_is_encrypted = is_encrypted
                    if entry_flags != 0:
                        entry_is_compressed = (entry_flags & 0x02) != 0 or entry_is_compressed
                        entry_is_encrypted = entry_is_encrypted or (entry_flags & 0x04) != 0
                    entries.append((name, offset, compressed_size, unpacked_size, entry_is_compressed, entry_is_encrypted, False))

        else:
            raise ValueError(f"unsupported FARC signature {signature!r} in {farc_path}")

        resolved: dict[str, bytes] = {}
        for name, offset, compressed_size, unpacked_size, is_compressed, is_encrypted, is_future_tone in entries:
            raw_size = compressed_size if is_compressed else unpacked_size
            if is_encrypted and is_future_tone:
                raw_size = 16 + self.align(raw_size, 16)
            elif is_encrypted:
                raw_size = self.align(raw_size, 16)
            raw = payload[offset : offset + raw_size]
            if is_encrypted:
                raw = self.decrypt_farc_bytes(raw, future_tone=is_future_tone)
                raw = raw[: compressed_size if is_compressed else unpacked_size]
            if is_compressed:
                raw = zlib.decompress(raw, wbits=16 + zlib.MAX_WBITS)
            resolved[name] = raw

        self.farc_cache[cache_key] = resolved
        return resolved

    def parse_sprite_set(self, data: bytes) -> dict[str, list[dict[str, int | float | bytes]]]:
        if len(data) < 32:
            raise ValueError("sprite payload too short")

        _signature, textures_offset, _texture_count, sprite_count, sprites_offset, _texture_names_offset, sprite_names_offset, _sprite_modes_offset = struct.unpack_from(
            "<IIIIIIII",
            data,
            0,
        )

        textures = self.parse_texture_set(data, textures_offset)
        sprite_names = self.parse_sprite_names(data, sprite_count, sprite_names_offset)
        sprites: list[dict[str, int | float]] = []
        for index in range(sprite_count):
            base = sprites_offset + index * 40
            texture_index, _zero, begin_x, begin_y, end_x, end_y, _ui_x, _ui_y, _ui_width, _ui_height = struct.unpack_from(
                "<IIffffffff",
                data,
                base,
            )
            texture = textures[texture_index]
            crop_left = max(0, round(begin_x * texture["width"]))
            crop_top = max(0, round(begin_y * texture["height"]))
            crop_right = min(texture["width"], round(end_x * texture["width"]))
            crop_bottom = min(texture["height"], round(end_y * texture["height"]))
            sprites.append(
                {
                    "index": index,
                    "name": sprite_names[index] if index < len(sprite_names) else f"sprite_{index:03d}",
                    "texture_index": texture_index,
                    "crop_left": crop_left,
                    "crop_top": crop_top,
                    "crop_width": max(1, crop_right - crop_left),
                    "crop_height": max(1, crop_bottom - crop_top),
                }
            )

        return {"textures": textures, "sprites": sprites}

    def parse_sprite_names(self, data: bytes, sprite_count: int, sprite_names_offset: int) -> list[str]:
        if sprite_count <= 0 or sprite_names_offset <= 0 or sprite_names_offset + sprite_count * 4 > len(data):
            return []

        offsets = struct.unpack_from(f"<{sprite_count}I", data, sprite_names_offset)
        names: list[str] = []
        for offset in offsets:
            if offset <= 0 or offset >= len(data):
                names.append("")
                continue
            end = data.find(b"\0", offset)
            if end == -1:
                end = len(data)
            names.append(data[offset:end].decode("ascii", errors="ignore"))
        return names

    def parse_texture_set(self, data: bytes, base_offset: int) -> list[dict[str, int | bytes]]:
        signature, texture_count, _info = struct.unpack_from("<III", data, base_offset)
        if signature != 0x03505854:
            raise ValueError(f"unexpected texture set signature 0x{signature:08X}")

        offsets = struct.unpack_from(f"<{texture_count}I", data, base_offset + 12)
        textures: list[dict[str, int | bytes]] = []
        for texture_offset in offsets:
            texture_base = base_offset + texture_offset
            texture_signature, sub_texture_count, _texture_info = struct.unpack_from("<III", data, texture_base)
            if texture_signature not in (0x04505854, 0x05505854):
                raise ValueError(f"unexpected texture signature 0x{texture_signature:08X}")

            sub_offsets = struct.unpack_from(f"<{sub_texture_count}I", data, texture_base + 12)
            first_sub_texture_offset = sub_offsets[0]
            sub_texture_base = texture_base + first_sub_texture_offset
            sub_signature, width, height, texture_format, _texture_id, data_size = struct.unpack_from(
                "<IIIIII",
                data,
                sub_texture_base,
            )
            if sub_signature != 0x02505854:
                raise ValueError(f"unexpected sub texture signature 0x{sub_signature:08X}")
            texture_payload = data[sub_texture_base + 24 : sub_texture_base + 24 + data_size]
            textures.append(
                {
                    "width": width,
                    "height": height,
                    "format": texture_format,
                    "mipmaps": sub_texture_count,
                    "payload": texture_payload,
                }
            )

        return textures

    def export_texture_png(self, texture: dict[str, int | bytes], output_path: Path) -> None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        texture_format = int(texture["format"])
        width = int(texture["width"])
        height = int(texture["height"])
        payload = bytes(texture["payload"])

        if texture_format == 1:
            raw_path = output_path.with_suffix(".rgb")
            try:
                raw_path.write_bytes(payload)
                self.run_command(
                    [
                        "ffmpeg",
                        "-y",
                        "-loglevel",
                        "error",
                        "-f",
                        "rawvideo",
                        "-pixel_format",
                        "rgb24",
                        "-video_size",
                        f"{width}x{height}",
                        "-i",
                        str(raw_path),
                        "-frames:v",
                        "1",
                        str(output_path),
                    ]
                )
            finally:
                raw_path.unlink(missing_ok=True)
            return

        if texture_format == 2:
            raw_path = output_path.with_suffix(".rgba")
            try:
                raw_path.write_bytes(payload)
                self.run_command(
                    [
                        "ffmpeg",
                        "-y",
                        "-loglevel",
                        "error",
                        "-f",
                        "rawvideo",
                        "-pixel_format",
                        "rgba",
                        "-video_size",
                        f"{width}x{height}",
                        "-i",
                        str(raw_path),
                        "-frames:v",
                        "1",
                        str(output_path),
                    ]
                )
            finally:
                raw_path.unlink(missing_ok=True)
            return

        dds_path = output_path.with_suffix(".dds")
        try:
            dds_path.write_bytes(
                self.build_dds_payload(
                    width=width,
                    height=height,
                    texture_format=texture_format,
                    payload=payload,
                    mipmaps=int(texture["mipmaps"]),
                )
            )
            self.run_command(
                [
                    "ffmpeg",
                    "-y",
                    "-loglevel",
                    "error",
                    "-i",
                    str(dds_path),
                    str(output_path),
                ]
            )
        finally:
            dds_path.unlink(missing_ok=True)

    def build_dds_payload(self, width: int, height: int, texture_format: int, payload: bytes, mipmaps: int) -> bytes:
        fourcc = TEXTURE_FOURCC.get(texture_format)
        if fourcc is None:
            raise ValueError(f"unsupported texture format for DDS export: {texture_format}")
        header = DDS_HEADER_STRUCT.pack(
            b"DDS ",
            124,
            0x1 | 0x2 | 0x4 | 0x1000 | 0x80000,
            height,
            width,
            len(payload),
            0,
            mipmaps,
            *([0] * 11),
            32,
            0x4,
            int.from_bytes(fourcc, "little"),
            0,
            0,
            0,
            0,
            0,
            0x1000,
            0,
            0,
            0,
            0,
        )
        return header + payload

    def decrypt_farc_bytes(self, payload: bytes, future_tone: bool) -> bytes:
        command = [
            "openssl",
            "enc",
            "-d",
            "-nopad",
            "-nosalt",
        ]
        input_payload = payload
        if future_tone:
            if len(payload) < 16:
                raise ValueError("Future Tone FARC entry is missing its IV")
            iv = payload[:16]
            input_payload = payload[16:]
            command.extend(
                [
                    "-aes-128-cbc",
                    "-K",
                    FARC_FT_KEY_HEX,
                    "-iv",
                    iv.hex(),
                ]
            )
        else:
            command.extend(
                [
                    "-aes-128-ecb",
                    "-K",
                    FARC_DT_KEY_HEX,
                ]
            )
        completed = subprocess.run(command, input=input_payload, stdout=subprocess.PIPE, check=True)
        return completed.stdout

    def decrypt_future_tone_header(self, payload: bytes, header_size: int) -> bytes:
        if len(payload) < 0x20:
            raise ValueError("Future Tone FARC header is too short")
        outer_iv = payload[0x10:0x20]
        encrypted_header = payload[0x20:header_size]
        command = [
            "openssl",
            "enc",
            "-aes-128-cbc",
            "-d",
            "-nopad",
            "-nosalt",
            "-K",
            FARC_FT_KEY_HEX,
            "-iv",
            outer_iv.hex(),
        ]
        completed = subprocess.run(command, input=encrypted_header, stdout=subprocess.PIPE, check=True)
        return completed.stdout

    def u32be(self, data: bytes, offset: int) -> int:
        return struct.unpack_from(">I", data, offset)[0]

    def read_c_string(self, data: bytes, offset: int, limit: int) -> tuple[str, int]:
        end = data.find(b"\x00", offset, limit)
        if end == -1:
            raise ValueError("unterminated string inside FARC header")
        name = data[offset:end].decode("utf-8")
        return name, end + 1

    def align(self, value: int, alignment: int) -> int:
        return (value + alignment - 1) // alignment * alignment

    def require_tool(self, tool_name: str) -> None:
        if shutil.which(tool_name) is None:
            raise EnvironmentError(f"required tool not found: {tool_name}")

    def run_command(self, command: list[str]) -> None:
        subprocess.run(command, check=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Extract native runtime overrides for the Weekender Girl vertical slice")
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Project root directory",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "native_dist" / "native_runtime_assets",
        help="Output directory for decoded runtime assets",
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    extractor = RuntimeAssetExtractor(args.root.resolve(), args.output.resolve())
    summary = extractor.run()
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#
# SPDX-FileCopyrightText: The LineageOS Project
# SPDX-License-Identifier: Apache-2.0
#

# KI5m vendor board config.
# Base kernel/partition/filesystem settings live in the common and SoC layers;
# only device-specific overrides belong here.

# Stock power clients require the legacy AIDL ndk_platform SONAME.
NEED_AIDL_NDK_PLATFORM_BACKEND := true

# shortcut: stock ELF files use PRODUCT_COPY_FILES until proper prebuilt modules are integrated.
BUILD_BROKEN_ELF_PREBUILT_PRODUCT_COPY_FILES := true

# AVB: vblmeta chains (test keys, bringup)
BOARD_AVB_VBMETA_SYSTEM := system system_ext product
BOARD_AVB_VBMETA_SYSTEM_KEY_PATH := external/avb/test/data/testkey_rsa2048.pem
BOARD_AVB_VBMETA_SYSTEM_ALGORITHM := SHA256_RSA2048
BOARD_AVB_VBMETA_SYSTEM_ROLLBACK_INDEX := $(PLATFORM_SECURITY_PATCH_TIMESTAMP)
BOARD_AVB_VBMETA_SYSTEM_ROLLBACK_INDEX_LOCATION := 1

BOARD_AVB_VBMETA_VENDOR := vendor vendor_dlkm odm odm_dlkm
BOARD_AVB_VBMETA_VENDOR_KEY_PATH := external/avb/test/data/testkey_rsa2048.pem
BOARD_AVB_VBMETA_VENDOR_ALGORITHM := SHA256_RSA2048
BOARD_AVB_VBMETA_VENDOR_ROLLBACK_INDEX := $(PLATFORM_SECURITY_PATCH_TIMESTAMP)
BOARD_AVB_VBMETA_VENDOR_ROLLBACK_INDEX_LOCATION := 2

# Sensors
SOONG_CONFIG_UNISOC_SENSORS_PLATFORM := ums9230-ki5m

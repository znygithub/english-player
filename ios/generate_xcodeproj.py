#!/usr/bin/env python3
"""Generate a clean, reproducible EnglishPlayer.xcodeproj with App + XCTest targets."""
import hashlib
import json
from pathlib import Path

IOS_ROOT = Path("/Users/neil/english-player/ios")
PROJ_DIR = IOS_ROOT / "EnglishPlayer.xcodeproj"
APP_DIR = IOS_ROOT / "EnglishPlayer"
TESTS_DIR = IOS_ROOT / "EnglishPlayerTests"
ASSETS_DIR = APP_DIR / "Assets.xcassets"

BUNDLE_ID = "ai.areta.englishplayer"
TEAM_ID = "JPN34MT3AC"
DEPLOYMENT_TARGET = "17.0"


def uid(seed: str) -> str:
    return hashlib.md5(seed.encode("utf-8")).hexdigest()[:24].upper()


def write_assets() -> None:
    (ASSETS_DIR / "AppIcon.appiconset").mkdir(parents=True, exist_ok=True)
    (ASSETS_DIR / "AccentColor.colorset").mkdir(parents=True, exist_ok=True)
    (ASSETS_DIR / "LaunchBackground.colorset").mkdir(parents=True, exist_ok=True)

    (ASSETS_DIR / "Contents.json").write_text(
        json.dumps({"info": {"author": "xcode", "version": 1}}, indent=2) + "\n",
        encoding="utf-8",
    )
    (ASSETS_DIR / "AppIcon.appiconset" / "Contents.json").write_text(
        json.dumps(
            {
                "images": [
                    {
                        "filename": "AppIcon-1024.png",
                        "idiom": "universal",
                        "platform": "ios",
                        "size": "1024x1024",
                    }
                ],
                "info": {"author": "xcode", "version": 1},
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (ASSETS_DIR / "AccentColor.colorset" / "Contents.json").write_text(
        json.dumps(
            {
                "colors": [
                    {
                        "color": {
                            "color-space": "srgb",
                            "components": {"alpha": "1.000", "blue": "0.965", "green": "0.510", "red": "0.231"},
                        },
                        "idiom": "universal",
                    }
                ],
                "info": {"author": "xcode", "version": 1},
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (ASSETS_DIR / "LaunchBackground.colorset" / "Contents.json").write_text(
        json.dumps(
            {
                "colors": [
                    {
                        "color": {
                            "color-space": "srgb",
                            "components": {"alpha": "1.000", "blue": "0.078", "green": "0.055", "red": "0.043"},
                        },
                        "idiom": "universal",
                    }
                ],
                "info": {"author": "xcode", "version": 1},
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def generate_pbxproj() -> None:
    app_swift_files = sorted(p.relative_to(APP_DIR).as_posix() for p in APP_DIR.rglob("*.swift"))
    test_swift_files = sorted(p.relative_to(TESTS_DIR).as_posix() for p in TESTS_DIR.rglob("*.swift"))

    PROJ_DIR.mkdir(parents=True, exist_ok=True)

    file_refs = []
    build_files = []
    app_sources_build_ids = []
    test_sources_build_ids = []
    app_resources_build_ids = []

    app_product_ref = uid("product:EnglishPlayer.app")
    test_product_ref = uid("product:EnglishPlayerTests.xctest")
    assets_file_ref = uid("fileref:Assets.xcassets")
    assets_build_id = uid("buildfile:Assets.xcassets")
    info_plist_ref = uid("fileref:Info.plist")

    file_refs.append(
        f'\t\t{app_product_ref} /* EnglishPlayer.app */ = {{isa = PBXFileReference; explicitFileType = wrapper.application; includeInIndex = 0; path = EnglishPlayer.app; sourceTree = BUILT_PRODUCTS_DIR; }};'
    )
    file_refs.append(
        f'\t\t{test_product_ref} /* EnglishPlayerTests.xctest */ = {{isa = PBXFileReference; explicitFileType = wrapper.cfbundle; includeInIndex = 0; path = EnglishPlayerTests.xctest; sourceTree = BUILT_PRODUCTS_DIR; }};'
    )
    file_refs.append(
        f'\t\t{assets_file_ref} /* Assets.xcassets */ = {{isa = PBXFileReference; lastKnownFileType = folder.assetcatalog; path = Assets.xcassets; sourceTree = "<group>"; }};'
    )
    file_refs.append(
        f'\t\t{info_plist_ref} /* Info.plist */ = {{isa = PBXFileReference; lastKnownFileType = text.plist.xml; path = Info.plist; sourceTree = "<group>"; }};'
    )
    build_files.append(
        f'\t\t{assets_build_id} /* Assets.xcassets in Resources */ = {{isa = PBXBuildFile; fileRef = {assets_file_ref} /* Assets.xcassets */; }};'
    )
    app_resources_build_ids.append(f"\t\t\t\t{assets_build_id} /* Assets.xcassets in Resources */,")

    app_group_children = [
        f"\t\t\t\t{assets_file_ref} /* Assets.xcassets */,",
        f"\t\t\t\t{info_plist_ref} /* Info.plist */,",
    ]
    for rel in app_swift_files:
        fref = uid(f"app-file:{rel}")
        bref = uid(f"app-build:{rel}")
        file_refs.append(
            f'\t\t{fref} /* {rel} */ = {{isa = PBXFileReference; lastKnownFileType = sourcecode.swift; path = "{rel}"; sourceTree = "<group>"; }};'
        )
        build_files.append(
            f'\t\t{bref} /* {rel} in Sources */ = {{isa = PBXBuildFile; fileRef = {fref} /* {rel} */; }};'
        )
        app_sources_build_ids.append(f"\t\t\t\t{bref} /* {rel} in Sources */,")
        app_group_children.append(f"\t\t\t\t{fref} /* {rel} */,")

    test_group_children = []
    for rel in test_swift_files:
        fref = uid(f"test-file:{rel}")
        bref = uid(f"test-build:{rel}")
        file_refs.append(
            f'\t\t{fref} /* {rel} */ = {{isa = PBXFileReference; lastKnownFileType = sourcecode.swift; path = "{rel}"; sourceTree = "<group>"; }};'
        )
        build_files.append(
            f'\t\t{bref} /* {rel} in Sources */ = {{isa = PBXBuildFile; fileRef = {fref} /* {rel} */; }};'
        )
        test_sources_build_ids.append(f"\t\t\t\t{bref} /* {rel} in Sources */,")
        test_group_children.append(f"\t\t\t\t{fref} /* {rel} */,")

    main_group_id = uid("group:main")
    app_group_id = uid("group:EnglishPlayer")
    tests_group_id = uid("group:EnglishPlayerTests")
    products_group_id = uid("group:Products")

    project_id = uid("project:EnglishPlayer")
    app_target_id = uid("target:EnglishPlayer")
    test_target_id = uid("target:EnglishPlayerTests")
    app_sources_phase = uid("phase:app-sources")
    app_frameworks_phase = uid("phase:app-frameworks")
    app_resources_phase = uid("phase:app-resources")
    test_sources_phase = uid("phase:test-sources")
    test_frameworks_phase = uid("phase:test-frameworks")
    test_resources_phase = uid("phase:test-resources")
    target_dep_id = uid("dep:test-on-app")
    proxy_id = uid("proxy:test-on-app")

    proj_cfg_list = uid("cfglist:project")
    app_cfg_list = uid("cfglist:app")
    test_cfg_list = uid("cfglist:test")
    proj_debug = uid("cfg:project:debug")
    proj_release = uid("cfg:project:release")
    app_debug = uid("cfg:app:debug")
    app_release = uid("cfg:app:release")
    test_debug = uid("cfg:test:debug")
    test_release = uid("cfg:test:release")

    pbx = f"""// !$*UTF8*$!
{{
	archiveVersion = 1;
	classes = {{
	}};
	objectVersion = 56;
	objects = {{

/* Begin PBXBuildFile section */
{chr(10).join(build_files)}
/* End PBXBuildFile section */

/* Begin PBXContainerItemProxy section */
		{proxy_id} /* PBXContainerItemProxy */ = {{
			isa = PBXContainerItemProxy;
			containerPortal = {project_id} /* Project object */;
			proxyType = 1;
			remoteGlobalIDString = {app_target_id};
			remoteInfo = EnglishPlayer;
		}};
/* End PBXContainerItemProxy section */

/* Begin PBXFileReference section */
{chr(10).join(file_refs)}
/* End PBXFileReference section */

/* Begin PBXFrameworksBuildPhase section */
		{app_frameworks_phase} /* Frameworks */ = {{
			isa = PBXFrameworksBuildPhase;
			buildActionMask = 2147483647;
			files = (
			);
			runOnlyForDeploymentPostprocessing = 0;
		}};
		{test_frameworks_phase} /* Frameworks */ = {{
			isa = PBXFrameworksBuildPhase;
			buildActionMask = 2147483647;
			files = (
			);
			runOnlyForDeploymentPostprocessing = 0;
		}};
/* End PBXFrameworksBuildPhase section */

/* Begin PBXGroup section */
		{main_group_id} = {{
			isa = PBXGroup;
			children = (
				{app_group_id} /* EnglishPlayer */,
				{tests_group_id} /* EnglishPlayerTests */,
				{products_group_id} /* Products */,
			);
			sourceTree = "<group>";
		}};
		{app_group_id} /* EnglishPlayer */ = {{
			isa = PBXGroup;
			children = (
{chr(10).join(app_group_children)}
			);
			path = EnglishPlayer;
			sourceTree = "<group>";
		}};
		{tests_group_id} /* EnglishPlayerTests */ = {{
			isa = PBXGroup;
			children = (
{chr(10).join(test_group_children)}
			);
			path = EnglishPlayerTests;
			sourceTree = "<group>";
		}};
		{products_group_id} /* Products */ = {{
			isa = PBXGroup;
			children = (
				{app_product_ref} /* EnglishPlayer.app */,
				{test_product_ref} /* EnglishPlayerTests.xctest */,
			);
			name = Products;
			sourceTree = "<group>";
		}};
/* End PBXGroup section */

/* Begin PBXNativeTarget section */
		{app_target_id} /* EnglishPlayer */ = {{
			isa = PBXNativeTarget;
			buildConfigurationList = {app_cfg_list} /* Build configuration list for PBXNativeTarget "EnglishPlayer" */;
			buildPhases = (
				{app_sources_phase} /* Sources */,
				{app_frameworks_phase} /* Frameworks */,
				{app_resources_phase} /* Resources */,
			);
			buildRules = (
			);
			dependencies = (
			);
			name = EnglishPlayer;
			productName = EnglishPlayer;
			productReference = {app_product_ref} /* EnglishPlayer.app */;
			productType = "com.apple.product-type.application";
		}};
		{test_target_id} /* EnglishPlayerTests */ = {{
			isa = PBXNativeTarget;
			buildConfigurationList = {test_cfg_list} /* Build configuration list for PBXNativeTarget "EnglishPlayerTests" */;
			buildPhases = (
				{test_sources_phase} /* Sources */,
				{test_frameworks_phase} /* Frameworks */,
				{test_resources_phase} /* Resources */,
			);
			buildRules = (
			);
			dependencies = (
				{target_dep_id} /* PBXTargetDependency */,
			);
			name = EnglishPlayerTests;
			productName = EnglishPlayerTests;
			productReference = {test_product_ref} /* EnglishPlayerTests.xctest */;
			productType = "com.apple.product-type.bundle.unit-test";
		}};
/* End PBXNativeTarget section */

/* Begin PBXProject section */
		{project_id} /* Project object */ = {{
			isa = PBXProject;
			attributes = {{
				BuildIndependentTargetsInParallel = 1;
				LastSwiftUpdateCheck = 1600;
				LastUpgradeCheck = 1600;
				TargetAttributes = {{
					{app_target_id} = {{
						CreatedOnToolsVersion = 16.0;
					}};
					{test_target_id} = {{
						CreatedOnToolsVersion = 16.0;
						TestTargetID = {app_target_id};
					}};
				}};
			}};
			buildConfigurationList = {proj_cfg_list} /* Build configuration list for PBXProject "EnglishPlayer" */;
			compatibilityVersion = "Xcode 14.0";
			developmentRegion = zh_CN;
			hasScannedForEncodings = 0;
			knownRegions = (
				en,
				Base,
				zh_CN,
			);
			mainGroup = {main_group_id};
			productRefGroup = {products_group_id} /* Products */;
			projectDirPath = "";
			projectRoot = "";
			targets = (
				{app_target_id} /* EnglishPlayer */,
				{test_target_id} /* EnglishPlayerTests */,
			);
		}};
/* End PBXProject section */

/* Begin PBXResourcesBuildPhase section */
		{app_resources_phase} /* Resources */ = {{
			isa = PBXResourcesBuildPhase;
			buildActionMask = 2147483647;
			files = (
{chr(10).join(app_resources_build_ids)}
			);
			runOnlyForDeploymentPostprocessing = 0;
		}};
		{test_resources_phase} /* Resources */ = {{
			isa = PBXResourcesBuildPhase;
			buildActionMask = 2147483647;
			files = (
			);
			runOnlyForDeploymentPostprocessing = 0;
		}};
/* End PBXResourcesBuildPhase section */

/* Begin PBXSourcesBuildPhase section */
		{app_sources_phase} /* Sources */ = {{
			isa = PBXSourcesBuildPhase;
			buildActionMask = 2147483647;
			files = (
{chr(10).join(app_sources_build_ids)}
			);
			runOnlyForDeploymentPostprocessing = 0;
		}};
		{test_sources_phase} /* Sources */ = {{
			isa = PBXSourcesBuildPhase;
			buildActionMask = 2147483647;
			files = (
{chr(10).join(test_sources_build_ids)}
			);
			runOnlyForDeploymentPostprocessing = 0;
		}};
/* End PBXSourcesBuildPhase section */

/* Begin PBXTargetDependency section */
		{target_dep_id} /* PBXTargetDependency */ = {{
			isa = PBXTargetDependency;
			target = {app_target_id} /* EnglishPlayer */;
			targetProxy = {proxy_id} /* PBXContainerItemProxy */;
		}};
/* End PBXTargetDependency section */

/* Begin XCBuildConfiguration section */
		{proj_debug} /* Debug */ = {{
			isa = XCBuildConfiguration;
			buildSettings = {{
				ALWAYS_SEARCH_USER_PATHS = NO;
				CLANG_ENABLE_MODULES = YES;
				CLANG_ENABLE_OBJC_ARC = YES;
				ENABLE_TESTABILITY = YES;
				GCC_OPTIMIZATION_LEVEL = 0;
				IPHONEOS_DEPLOYMENT_TARGET = {DEPLOYMENT_TARGET};
				SDKROOT = iphoneos;
				SWIFT_OPTIMIZATION_LEVEL = "-Onone";
				SWIFT_VERSION = 5.0;
			}};
			name = Debug;
		}};
		{proj_release} /* Release */ = {{
			isa = XCBuildConfiguration;
			buildSettings = {{
				ALWAYS_SEARCH_USER_PATHS = NO;
				CLANG_ENABLE_MODULES = YES;
				CLANG_ENABLE_OBJC_ARC = YES;
				IPHONEOS_DEPLOYMENT_TARGET = {DEPLOYMENT_TARGET};
				SDKROOT = iphoneos;
				SWIFT_COMPILATION_MODE = wholemodule;
				SWIFT_OPTIMIZATION_LEVEL = "-O";
				SWIFT_VERSION = 5.0;
			}};
			name = Release;
		}};
		{app_debug} /* Debug */ = {{
			isa = XCBuildConfiguration;
			buildSettings = {{
				ASSETCATALOG_COMPILER_APPICON_NAME = AppIcon;
				ASSETCATALOG_COMPILER_GLOBAL_ACCENT_COLOR_NAME = AccentColor;
				CODE_SIGN_STYLE = Automatic;
				CURRENT_PROJECT_VERSION = 1;
				DEVELOPMENT_TEAM = {TEAM_ID};
				GENERATE_INFOPLIST_FILE = NO;
				INFOPLIST_FILE = EnglishPlayer/Info.plist;
				IPHONEOS_DEPLOYMENT_TARGET = {DEPLOYMENT_TARGET};
				LD_RUNPATH_SEARCH_PATHS = (
					"$(inherited)",
					"@executable_path/Frameworks",
				);
				MARKETING_VERSION = 1.0;
				PRODUCT_BUNDLE_IDENTIFIER = {BUNDLE_ID};
				PRODUCT_NAME = "$(TARGET_NAME)";
				SUPPORTED_PLATFORMS = "iphoneos iphonesimulator";
				SUPPORTS_MACCATALYST = NO;
				SWIFT_EMIT_LOC_STRINGS = YES;
				TARGETED_DEVICE_FAMILY = "1,2";
			}};
			name = Debug;
		}};
		{app_release} /* Release */ = {{
			isa = XCBuildConfiguration;
			buildSettings = {{
				ASSETCATALOG_COMPILER_APPICON_NAME = AppIcon;
				ASSETCATALOG_COMPILER_GLOBAL_ACCENT_COLOR_NAME = AccentColor;
				CODE_SIGN_STYLE = Automatic;
				CURRENT_PROJECT_VERSION = 1;
				DEVELOPMENT_TEAM = {TEAM_ID};
				GENERATE_INFOPLIST_FILE = NO;
				INFOPLIST_FILE = EnglishPlayer/Info.plist;
				IPHONEOS_DEPLOYMENT_TARGET = {DEPLOYMENT_TARGET};
				LD_RUNPATH_SEARCH_PATHS = (
					"$(inherited)",
					"@executable_path/Frameworks",
				);
				MARKETING_VERSION = 1.0;
				PRODUCT_BUNDLE_IDENTIFIER = {BUNDLE_ID};
				PRODUCT_NAME = "$(TARGET_NAME)";
				SUPPORTED_PLATFORMS = "iphoneos iphonesimulator";
				SUPPORTS_MACCATALYST = NO;
				SWIFT_EMIT_LOC_STRINGS = YES;
				TARGETED_DEVICE_FAMILY = "1,2";
			}};
			name = Release;
		}};
		{test_debug} /* Debug */ = {{
			isa = XCBuildConfiguration;
			buildSettings = {{
				BUNDLE_LOADER = "$(TEST_HOST)";
				CODE_SIGN_STYLE = Automatic;
				DEVELOPMENT_TEAM = {TEAM_ID};
				GENERATE_INFOPLIST_FILE = YES;
				IPHONEOS_DEPLOYMENT_TARGET = {DEPLOYMENT_TARGET};
				PRODUCT_BUNDLE_IDENTIFIER = "{BUNDLE_ID}.tests";
				PRODUCT_NAME = "$(TARGET_NAME)";
				SUPPORTED_PLATFORMS = "iphoneos iphonesimulator";
				TEST_HOST = "$(BUILT_PRODUCTS_DIR)/EnglishPlayer.app/$(BUNDLE_EXECUTABLE_FOLDER_PATH)/EnglishPlayer";
			}};
			name = Debug;
		}};
		{test_release} /* Release */ = {{
			isa = XCBuildConfiguration;
			buildSettings = {{
				BUNDLE_LOADER = "$(TEST_HOST)";
				CODE_SIGN_STYLE = Automatic;
				DEVELOPMENT_TEAM = {TEAM_ID};
				GENERATE_INFOPLIST_FILE = YES;
				IPHONEOS_DEPLOYMENT_TARGET = {DEPLOYMENT_TARGET};
				PRODUCT_BUNDLE_IDENTIFIER = "{BUNDLE_ID}.tests";
				PRODUCT_NAME = "$(TARGET_NAME)";
				SUPPORTED_PLATFORMS = "iphoneos iphonesimulator";
				TEST_HOST = "$(BUILT_PRODUCTS_DIR)/EnglishPlayer.app/$(BUNDLE_EXECUTABLE_FOLDER_PATH)/EnglishPlayer";
			}};
			name = Release;
		}};
/* End XCBuildConfiguration section */

/* Begin XCConfigurationList section */
		{proj_cfg_list} /* Build configuration list for PBXProject "EnglishPlayer" */ = {{
			isa = XCConfigurationList;
			buildConfigurations = (
				{proj_debug} /* Debug */,
				{proj_release} /* Release */,
			);
			defaultConfigurationIsVisible = 0;
			defaultConfigurationName = Release;
		}};
		{app_cfg_list} /* Build configuration list for PBXNativeTarget "EnglishPlayer" */ = {{
			isa = XCConfigurationList;
			buildConfigurations = (
				{app_debug} /* Debug */,
				{app_release} /* Release */,
			);
			defaultConfigurationIsVisible = 0;
			defaultConfigurationName = Release;
		}};
		{test_cfg_list} /* Build configuration list for PBXNativeTarget "EnglishPlayerTests" */ = {{
			isa = XCConfigurationList;
			buildConfigurations = (
				{test_debug} /* Debug */,
				{test_release} /* Release */,
			);
			defaultConfigurationIsVisible = 0;
			defaultConfigurationName = Release;
		}};
/* End XCConfigurationList section */
	}};
	rootObject = {project_id} /* Project object */;
}}
"""
    (PROJ_DIR / "project.pbxproj").write_text(pbx, encoding="utf-8")

    # Shared scheme so xcodebuild test & build work seamlessly from CLI
    schemes_dir = PROJ_DIR / "xcshareddata" / "xcschemes"
    schemes_dir.mkdir(parents=True, exist_ok=True)
    scheme_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Scheme LastUpgradeVersion="1600" version="1.7">
   <BuildAction parallelizeBuildables="YES" buildImplicitDependencies="YES">
      <BuildActionEntries>
         <BuildActionEntry buildForTesting="YES" buildForRunning="YES" buildForProfiling="YES" buildForArchiving="YES" buildForAnalyzing="YES">
            <BuildableReference BuildableIdentifier="primary" BlueprintIdentifier="{app_target_id}" BuildableName="EnglishPlayer.app" BlueprintName="EnglishPlayer" ReferencedContainer="container:EnglishPlayer.xcodeproj"/>
         </BuildActionEntry>
      </BuildActionEntries>
   </BuildAction>
   <TestAction buildConfiguration="Debug" selectedDebuggerIdentifier="Xcode.DebuggerFoundation.Debugger.LLDB" selectedLauncherIdentifier="Xcode.DebuggerFoundation.Launcher.LLDB" shouldUseLaunchSchemeArgsEnv="YES">
      <Testables>
         <TestableReference skipped="NO">
            <BuildableReference BuildableIdentifier="primary" BlueprintIdentifier="{test_target_id}" BuildableName="EnglishPlayerTests.xctest" BlueprintName="EnglishPlayerTests" ReferencedContainer="container:EnglishPlayer.xcodeproj"/>
         </TestableReference>
      </Testables>
   </TestAction>
   <LaunchAction buildConfiguration="Debug" selectedDebuggerIdentifier="Xcode.DebuggerFoundation.Debugger.LLDB" selectedLauncherIdentifier="Xcode.DebuggerFoundation.Launcher.LLDB" launchStyle="0" useCustomWorkingDirectory="NO" ignoresPersistentStateOnLaunch="NO" debugDocumentVersioning="YES" debugServiceExtension="internal" allowLocationSimulation="YES">
      <BuildableProductRunnable runnableDebuggingMode="0">
         <BuildableReference BuildableIdentifier="primary" BlueprintIdentifier="{app_target_id}" BuildableName="EnglishPlayer.app" BlueprintName="EnglishPlayer" ReferencedContainer="container:EnglishPlayer.xcodeproj"/>
      </BuildableProductRunnable>
   </LaunchAction>
</Scheme>
"""
    (schemes_dir / "EnglishPlayer.xcscheme").write_text(scheme_xml, encoding="utf-8")
    print(f"Generated {PROJ_DIR} ({len(app_swift_files)} app Swift files, {len(test_swift_files)} test files)")


if __name__ == "__main__":
    write_assets()
    generate_pbxproj()

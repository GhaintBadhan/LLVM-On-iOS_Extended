# Quick configurations
ROOT := $(CURDIR)
OS_VER ?= 17.0
LLVM_ARCH := AArch64
APPLE_ARCH := arm64
TARGET_TRIPLE := $(APPLE_ARCH)-apple-ios$(OS_VER)
SWIFT_BRANCH ?= swift-6.4.0-RELEASE
SWIFT_SOURCE_DIR ?= $(ROOT)/swift
SWIFT_TOOLCHAIN_ZIP := SwiftToolchain.zip
SWIFT_TOOLCHAIN_ROOT ?= SwiftToolchain-iphoneos

# Helper function
define log_info
	@echo "\033[32m\033[1m[*] \033[0m\033[32m$(1)\033[0m"
endef

# Main Target
.PHONY: all swift swift-toolchain install-nyxian-swift-toolchain verify-swift-toolchain clean-artifacts clean preflight prepare-assembly-headers assemble-existing package-existing
all: LLVM.xcframework

preflight:
	bash Scripts/preflight.sh

# Fetch & Build Swift and LLVM for iOS
swift:
	$(call log_info,fetching swift sources ($(SWIFT_BRANCH)))
	SWIFT_BRANCH="$(SWIFT_BRANCH)" SWIFT_SOURCE_DIR="$(SWIFT_SOURCE_DIR)" Scripts/build-swift-toolchain.sh fetch
	$(call log_info,bypassing lld darwin incompatibility)
	python3 Scripts/patch-lld.py llvm-project/lld/MachO/InputFiles.cpp

build/LLVMClangSwift_iphoneos/llvm-macosx-x86_64:
	mkdir -p build/LLVMClangSwift_iphoneos; cd build/LLVMClangSwift_iphoneos; ln -sfn llvm-macosx-arm64 llvm-macosx-x86_64

.SwiftToolchain-iphoneos: swift build/LLVMClangSwift_iphoneos/llvm-macosx-x86_64
	$(call log_info,building iOS-native swift toolchain ($(SWIFT_BRANCH)))
	SWIFT_BRANCH="$(SWIFT_BRANCH)" SWIFT_SOURCE_DIR="$(SWIFT_SOURCE_DIR)" Scripts/build-swift-toolchain.sh build
	touch .SwiftToolchain-iphoneos

$(SWIFT_TOOLCHAIN_ZIP): .SwiftToolchain-iphoneos
	$(call log_info,packaging iOS-native swift toolchain)
	Scripts/build-swift-toolchain.sh package

swift-toolchain: $(SWIFT_TOOLCHAIN_ZIP)

install-nyxian-swift-toolchain: $(SWIFT_TOOLCHAIN_ZIP)
	$(call log_info,installing swift toolchain ($(SWIFT_BRANCH)) into Nyxian Shared resources)
	Scripts/build-swift-toolchain.sh install-nyxian

verify-swift-toolchain:
	Scripts/build-swift-toolchain.sh verify-host

# Bundle
SDK = $(shell xcrun --sdk iphoneos --show-sdk-path)
SWIFT_STATIC_LIBS = $(wildcard $(SWIFT_TOOLCHAIN_ROOT)/lib/libswift*.a) \
                    $(wildcard $(SWIFT_TOOLCHAIN_ROOT)/lib/lib_CompilerRegexParser.a) \
                    $(wildcard $(SWIFT_TOOLCHAIN_ROOT)/lib/libclang*.a) \
                    $(wildcard $(SWIFT_TOOLCHAIN_ROOT)/lib/liblld*.a) \
                    $(wildcard $(SWIFT_TOOLCHAIN_ROOT)/lib/libLLVM*.a) \
                    $(ROOT)/build/LLVMClangSwift_iphoneos/cmark-iphoneos-arm64/src/libcmark-gfm.a \
                    $(ROOT)/build/LLVMClangSwift_iphoneos/cmark-iphoneos-arm64/extensions/libcmark-gfm-extensions.a
SWIFT_HOST_COMPILER_DYLIBS = $(wildcard $(SWIFT_TOOLCHAIN_ROOT)/lib/swift/host/compiler/lib_Compiler*.dylib)

LLVM.xcframework: swift-toolchain
LLVM.xcframework:
	$(MAKE) prepare-assembly-headers
	$(MAKE) assemble-existing

# The original header collection order is intentionally unchanged.
prepare-assembly-headers:
	$(call log_info,bundling LLVM xcframework headers)
	-rm -rf Headers
	mkdir Headers
	cp -r "$(SWIFT_TOOLCHAIN_ROOT)"/include/* Headers/
	cp -r llvm-project/lld/include/* Headers/
	cp -r llvm-project/clang/include/* Headers/
	cp -r llvm-project/llvm/include/* Headers/
	cp -r build/LLVMClangSwift_iphoneos/llvm-iphoneos-arm64/tools/clang/include/* Headers/
	rm -rf Headers/swift/Bridging
	cp -r "$(SWIFT_SOURCE_DIR)"/include/* Headers/
	cp -r "$(SWIFT_SOURCE_DIR)"/stdlib/public/SwiftShims/* Headers/

# No source fetch, CMake, Ninja, or compiler build dependency.
assemble-existing:
	test -f Headers/llvm-c/Core.h
	test -f Headers/swift/FrontendTool/FrontendTool.h
	$(call log_info,bundling CoreCompilerSupportLibs)
	-rm -rf CoreCompilerSupportLibs
	mkdir CoreCompilerSupportLibs
	cp $(SWIFT_HOST_COMPILER_DYLIBS) CoreCompilerSupportLibs/
	$(call log_info,create llvm.a)
	-rm -rf llvm.a
	libtool -static -o llvm.a $(SWIFT_STATIC_LIBS)
	bash Scripts/verify-cmark.sh llvm.a
	$(call log_info,bundling LLVM xcframework)
	-rm -rf LLVM.xcframework
	xcodebuild -create-xcframework -library "./llvm.a" -headers "Headers" -output LLVM.xcframework

package-existing:
	Scripts/build-swift-toolchain.sh package

# Cleanup: remove generated deliverables only; preserve fetched sources and build state.
clean-artifacts:
	rm -f llvm.a SwiftToolchain.zip .SwiftToolchain-iphoneos
	rm -rf CoreCompilerSupportLibs LLVM.xcframework Headers SwiftToolchain SwiftToolchain-iphoneos

clean: clean-artifacts
	$(call log_info,generated deliverables removed; source checkouts and build intermediates retained)

.PHONY: framework-existing
framework-existing: prepare-assembly-headers
	$(MAKE) assemble-existing

import PackageModel

@_cdecl("V81ManifestProbe")
public func v81ModelProbe() -> Int32 {
    let first = PackageIdentity.plain("V81LocalPackage")
    let second = PackageIdentity.plain("v81localpackage")
    let different = PackageIdentity.plain("OtherPackage")
    guard first.description == "V81LocalPackage",
          first == second, first != different else { return 1 }
    return 0
}

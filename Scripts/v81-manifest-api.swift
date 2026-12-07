import PackageDescription

@_cdecl("V81ManifestProbe")
public func v81ManifestProbe() -> Int32 {
    let package = Package(
        name: "V81LocalPackage",
        products: [.library(name: "V81Library", targets: ["V81Core"])],
        targets: [.target(name: "V81Core"), .testTarget(name: "V81Tests", dependencies: ["V81Core"])]
    )
    guard package.name == "V81LocalPackage",
          package.products.map({$0.name}) == ["V81Library"],
          package.targets.map({$0.name}) == ["V81Core","V81Tests"],
          package.dependencies.isEmpty else { return 1 }
    return 0
}

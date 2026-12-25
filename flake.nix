{
  description = "nxXtend - NixOS package management automation tool";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  };

  outputs =
    { self, nixpkgs }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
      ];

      forAllSystems = nixpkgs.lib.genAttrs systems;
    in
    {
      packages = forAllSystems (
        system:
        let
          pkgs = import nixpkgs {
            inherit system;
          };
        in
        {
          default = pkgs.python3Packages.buildPythonApplication {
            pname = "nxXtend";
            version = "0.3.1";

            src = ./.;

            pyproject = true;

            build-system = [
              pkgs.python3Packages.setuptools
            ];

            dependencies = with pkgs.python3Packages; [
              requests
              rich
              toml
            ];

            nativeBuildInputs = [
              pkgs.scdoc
              pkgs.installShellFiles
            ];

            postInstall = ''
              SOURCE_DATE_EPOCH=${toString self.lastModified} scdoc < man/nx.1.scd > nx.1
              installManPage nx.1
            '';
          };
        }
      );

      devShells = forAllSystems (
        system:
        let
          pkgs = import nixpkgs {
            inherit system;
          };
        in
        {
          default = pkgs.mkShell {
            packages = [
              pkgs.python3
              pkgs.python3Packages.pytest
            ];
          };
        }
      );
    };
}

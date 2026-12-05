{
  description = "Find upcoming concerts near home for a hand-curated artist list";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs =
    { self, nixpkgs }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
        "x86_64-darwin"
        "aarch64-darwin"
      ];
      forAllSystems = f: nixpkgs.lib.genAttrs systems (system: f (import nixpkgs { inherit system; }));
    in
    {
      packages = forAllSystems (
        pkgs:
        let
          python = pkgs.python312;
          concert-discovery = python.pkgs.buildPythonApplication {
            pname = "concert-discovery";
            version = "0.1.0";
            pyproject = true;
            src = ./.;

            nativeBuildInputs = [ python.pkgs.setuptools ];

            doCheck = true;
            checkPhase = ''
              runHook preCheck
              python -m unittest discover -s tests -v
              runHook postCheck
            '';

            meta = {
              description = "Find upcoming concerts near home for a hand-curated artist list";
              mainProgram = "concert-discovery";
            };
          };
        in
        {
          inherit concert-discovery;
          default = concert-discovery;
        }
      );

      apps = forAllSystems (pkgs: {
        default = {
          type = "app";
          program = "${self.packages.${pkgs.stdenv.hostPlatform.system}.default}/bin/concert-discovery";
        };
      });

      devShells = forAllSystems (pkgs: {
        default = pkgs.mkShell {
          packages = [
            pkgs.python312
            pkgs.ruff
            pkgs.uv
            pkgs.gnumake
          ]
          # Headless browser used by the *-rendered feed adapters. nixpkgs has
          # no Chromium on Darwin; there the provider auto-detects the
          # system Chrome/Chromium (or set CONCERT_DISCOVERY_BROWSER).
            ++ pkgs.lib.optionals pkgs.stdenv.hostPlatform.isLinux [ pkgs.chromium ];

          shellHook = ''
            echo "concert-discovery dev shell — python $(python --version 2>&1 | cut -d' ' -f2)"
          '';
        };
      });

      formatter = forAllSystems (pkgs: pkgs.nixfmt);
    };
}

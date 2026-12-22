{
  description = "Veil - local-first privacy platform";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      system = "x86_64-linux";
      pkgs = import nixpkgs { inherit system; };
      schemaPath = pkgs.lib.concatMapStringsSep ":" (pkg: "${pkg}/share/gsettings-schemas/${pkg.name}") [
        pkgs.gtk3
        pkgs.gsettings-desktop-schemas
      ];
      runtimeLibraries = with pkgs; [ stdenv.cc.cc.lib zlib pango glib harfbuzz fontconfig webkitgtk_4_1 ];
      fonts = pkgs.makeFontsConf {
        fontDirectories = with pkgs; [ dejavu_fonts noto-fonts noto-fonts-cjk-sans noto-fonts-color-emoji ];
      };
      desktopLauncher = pkgs.writeShellScriptBin "veil-run" ''
        export LD_LIBRARY_PATH="${pkgs.lib.makeLibraryPath runtimeLibraries}"
        export XDG_DATA_DIRS="${schemaPath}:''${XDG_DATA_DIRS:-/usr/local/share:/usr/share}"
        export FONTCONFIG_FILE="${fonts}"
        export PATH="${pkgs.lib.makeBinPath [ pkgs.coreutils pkgs.xdg-utils pkgs.glib ]}:''${PATH:-/run/current-system/sw/bin:/usr/bin:/bin}"
        export SSL_CERT_FILE="${pkgs.cacert}/etc/ssl/certs/ca-bundle.crt"
        export VEIL_PACKAGED_PYTHON="${pkgs.python312}/bin/python3.12"
        exec "$@"
      '';
      desktopRuntime = pkgs.symlinkJoin {
        name = "veil-desktop-runtime";
        paths = [ desktopLauncher pkgs.bubblewrap ];
      };
      devShell = x11Workaround: pkgs.mkShell {
        packages = with pkgs; [
          python312
          nodejs_22
          rustc
          cargo
          rustfmt
          clippy
          pkg-config
          git
          gh
          gcc
          gnumake
          perl
          openssl
          glib
          gtk3
          gsettings-desktop-schemas
          webkitgtk_4_1
          librsvg
          wrapGAppsHook4
        ];

        shellHook = ''
          export LD_LIBRARY_PATH="${pkgs.lib.makeLibraryPath runtimeLibraries}:$LD_LIBRARY_PATH"
          export XDG_DATA_DIRS="${schemaPath}:''${XDG_DATA_DIRS:-/usr/local/share:/usr/share}"
          ${pkgs.lib.optionalString x11Workaround ''
            export GDK_BACKEND=x11
            export WEBKIT_DISABLE_DMABUF_RENDERER=1
          ''}
          echo ""
          echo "================================"
          echo "    VEIL Development Environment"
          echo "================================"
          echo ""
          echo "Python: $(python3 --version)"
          echo "Node:   $(node --version)"
          echo "Rust:   $(rustc --version)"
          echo ""
        '';
      };
    in
    {
      packages.${system}.desktop-runtime = desktopRuntime;
      devShells.${system} = {
        default = devShell false;
        nixos-x11 = devShell true;
      };
    };
}

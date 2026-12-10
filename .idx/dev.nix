{ pkgs, ... }: {
  channel = "stable-24.11";

  packages = [
    pkgs.python312
    pkgs.python312Packages.pip
    pkgs.google-cloud-sdk
  ];

  env = {
    PYTHONUNBUFFERED = "1";
    PYTHONDONTWRITEBYTECODE = "1";
  };

  idx = {
    extensions = [
      "ms-python.python"
    ];

    workspace = {
      onCreate = {
        setup-venv = ''
          python3 -m venv .venv
          .venv/bin/python -m pip install --quiet --upgrade pip
          .venv/bin/python -m pip install --quiet -r requirements.txt
          touch .venv/.installed
        '';
        default.openFiles = [ "README.md" ];
      };
      onStart = {
        sync-venv = ''
          if [ ! -x .venv/bin/python ]; then
            python3 -m venv .venv
            .venv/bin/python -m pip install --quiet --upgrade pip
            .venv/bin/python -m pip install --quiet -r requirements.txt
            touch .venv/.installed
          elif [ ! -f .venv/.installed ] || [ requirements.txt -nt .venv/.installed ]; then
            .venv/bin/python -m pip install --quiet -r requirements.txt
            touch .venv/.installed
          fi
        '';
      };
    };

    previews = {
      enable = true;
      previews = {
        web = {
          command = [
            "sh"
            "-c"
            "if [ ! -x .venv/bin/python ]; then python3 -m venv .venv && .venv/bin/python -m pip install --quiet -r requirements.txt && touch .venv/.installed; fi && exec .venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port $PORT"
          ];
          manager = "web";
        };
      };
    };
  };
}

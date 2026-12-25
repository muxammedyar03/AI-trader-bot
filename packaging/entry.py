"""PyInstaller kirish nuqtasi. `--bot <buyruq>` botning o'zini ishga tushiradi, aks holda dashboard ochiladi."""
import sys

if len(sys.argv) > 1 and sys.argv[1] == "--bot":
    for _n in ("stdout", "stderr"):
        if getattr(sys, _n) is None:
            import os
            setattr(sys, _n, open(os.devnull, "w"))
    sys.argv = ["trader", *sys.argv[2:]]
    from trader.__main__ import run_cli
    run_cli()
elif sys.argv[1:] == ["--smoke"]:
    from trader.dashboard.app import smoke
    smoke()
else:
    from trader.dashboard.app import main
    main()

"""Point d'entrée de l'exécutable : un double-clic ouvre l'application."""
import sys

from ambilight.cli import main

if __name__ == "__main__":
    args = sys.argv[1:]
    if not {"--gui", "--list", "--test", "--install-version"} & set(args):
        args = ["--gui", *args]            # sans option : l'interface (--background pour démarrer réduit)
    raise SystemExit(main(args))

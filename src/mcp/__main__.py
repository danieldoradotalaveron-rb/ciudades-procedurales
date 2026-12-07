"""``python -m src.mcp {pipeline|catalog}``: serve over stdio."""
import sys

from .base import serve


def main(argv=None) -> int:
    which = (argv if argv is not None else sys.argv[1:])[:1]
    if which == ["pipeline"]:
        from .pipeline import PipelineServer as S
    elif which == ["catalog"]:
        from .catalog import CatalogServer as S
    else:
        print("usage: python -m src.mcp {pipeline|catalog}", file=sys.stderr)
        return 2
    serve(server=S())
    return 0


if __name__ == "__main__":
    sys.exit(main())

import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    if len(sys.argv) == 3 and sys.argv[1] == "--write-card":
        from momanager.card import helper_main
        sys.exit(helper_main(sys.argv[2]))
    from momanager.app import main
    sys.exit(main())

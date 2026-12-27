"""Where the packed Windows program begins."""

import multiprocessing

from munchi.__main__ import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()

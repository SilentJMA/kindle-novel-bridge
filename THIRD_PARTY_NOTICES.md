# Third-party notices

`kindle-novel-bridge` is licensed under GPL-3.0-or-later (see `LICENSE`).
The Docker image and source distribution include or depend on the following
components. Their licenses apply to those components; this file is a notice,
not a replacement for their license texts.

| Component | Version / source | License |
|---|---|---|
| [lightnovel-crawler](https://github.com/lncrawl/lightnovel-crawler) | 4.14.0, installed in the image | GPL-3.0-or-later |
| [FastAPI](https://github.com/fastapi/fastapi) | 0.168.3 | MIT |
| [Uvicorn](https://github.com/encode/uvicorn) | 0.58.0 | BSD-3-Clause |
| [Typer](https://github.com/fastapi/typer) | 0.29.5 | MIT |
| [DejaVu fonts](https://dejavu-fonts.github.io/) (`fonts-dejavu-core`) | Debian package in the image | Bitstream Vera / DejaVu license |
| Python base image | `python:3.12-slim` (Debian) | PSF and Debian component licenses |

The web UI is plain HTML, CSS and JavaScript with no bundled third-party
libraries.

Because the image ships `lightnovel-crawler`, redistribution of the image is
subject to GPL-3.0-or-later. The source for this project is this repository;
the upstream crawler source is the linked project above.

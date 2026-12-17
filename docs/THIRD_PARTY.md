# Third-party components

- xterm.js 5.5.0 (`@xterm/xterm`), MIT; copyright the xterm.js authors, SourceLair, and Christopher Jeffrey.
- xterm.js fit addon 0.10.0 (`@xterm/addon-fit`), MIT; copyright the xterm.js authors.
- xterm.js WebGL addon 0.18.0 (`@xterm/addon-webgl`), MIT; copyright the xterm.js authors.
  The upstream licenses accompany the vendored assets in `static/vendor/LICENSE-*.txt`.
- [pyte 0.8.2](https://github.com/selectel/pyte) is optional and unmodified, licensed under LGPL-3.0. The portable onedir build must keep pyte as a separate, replaceable importable package, include its license and notices, and be checked before release; that packaging has not yet been verified.
- [wcwidth](https://github.com/jquast/wcwidth), a pyte dependency, is MIT licensed. Include its license and notices in the portable distribution.
- The portable bundle includes CPython 3.13.13 and its license in `_bootstrap/LICENSE.txt`.
- Maven Pro 2.103 is distributed under SIL Open Font License 1.1 with the reserved font name Maven Pro. The authors' notice and full license are in `static/assets/fonts/OFL.txt`.
- Portable builds copy the license and notice files from the exact distributions in `scripts/setup/requirements.lock` to `licenses/<package>-<version>/`. Inspect those files and the final archive before distributing a release. The lock covers the application runtime. Review build tool components, native libraries and artwork separately.

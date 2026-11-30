# Coding standards

## Configuration

- Use `.jsonc` for TermGrid-owned, hand-edited configuration and load it with the shared JSONC loader in `backend/jsonc.py`. Keep the required formats for tool-mandated manifests and generated records.
- Keep user-selectable layouts in the application root and shared defaults and template catalogs in `config/`.

- Configuration files must be self-contained. Define the configuration in the file itself; do not depend on values or configuration files in the application's data directory or other external locations.
- When a value is not defined in a configuration file, use the corresponding value from the default configuration.

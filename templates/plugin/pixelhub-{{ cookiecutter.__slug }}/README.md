# {{ cookiecutter.app_id | slugify }}

This directory is an isolated PixelHub data directory. The plugin is
`plugins/{{ cookiecutter.app_id | slugify }}.py`. Edit that file to change the app.
Keep the file name stable so existing settings stay associated with it.

From a PixelHub checkout, run the following commands with the project’s
Python environment. Adjust the relative path if you generated it elsewhere.

```sh
uv run python pixelhub-{{ cookiecutter.app_id | slugify }}/check.py
uv run pixelhub --data-dir pixelhub-{{ cookiecutter.app_id | slugify }} apps
uv run pixelhub --data-dir pixelhub-{{ cookiecutter.app_id | slugify }} render --app {{ cookiecutter.app_id | slugify }} --out sign.png
```

The check uses fixed UTC time, default settings and four reference images.
Inspect any `.actual.png` output. Pass `--record` to the check only when you
intend to replace the reference images, then review all four in `golden/`.

For a live installation, review the code and copy only the plugin file into
the service's data directory under `plugins/`. Restart PixelHub, select the
display and edit the sign in Apps. Plugins run with the service's privileges.

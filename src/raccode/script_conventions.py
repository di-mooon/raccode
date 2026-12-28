"""Files of JavaScript and TypeScript a framework loads by their place and name: nobody imports them. The lists are those of the frameworks' own sources
and documentation.

    is_loaded_by_framework(path)     True when a framework the package depends on would load this file"""
import functools
import posixpath
import re

from raccode.script_modules import ENDING_PATTERN, joined_path, read_loose_json, script_modules

NEXT = (r"(?:src/)?app/(?:.*/)?(?:page|layout|template|loading|error|global-error|not-found|global-not-found|forbidden|unauthorized|default|route|sitemap"
        r"|(?:icon|apple-icon|opengraph-image|twitter-image)\d?)|(?:src/)?app/(?:robots|manifest)|(?:src/)?pages/.*"
        r"|(?:src/)?(?:middleware|proxy|instrumentation|instrumentation-client|mdx-components)")
NITRO = r"(?:server/)?(?:api|routes|middleware|plugins|tasks)/.*"
NUXT = (r"(?:layers/[^/]+/)?(?:(?:app/|src/)?(?:(?:layouts|pages)/.*|(?:middleware|plugins|modules)/[^/]+(?:/index)?|app|error|app\.config|router\.options)"
        r"|(?:src/)?server/(?:api|routes|middleware|plugins|tasks)/.*)")
REACT_ROUTER = r"(?:app|src)/(?:root|routes|entry\.(?:client|server))"
FLAT_ROUTES = r"(?:app|src)/routes/.*"
TANSTACK = r"(?:src|app)/(?:router|start|client|server|ssr)"   # the files of routes/ have an ignored prefix: script_modules.ROUTERS
SOLID = r"src/(?:routes/.*|app|entry-client|entry-server|middleware(?:/index)?)"
QWIK = r"src/(?:routes/.*|root|entry\.[\w.-]+)"
MEDUSA = r"src/(?:api|jobs|links|subscribers|workflows|loaders|admin/(?:widgets|routes))/.*"
DOCUSAURUS = r"src/(?:pages/(?!(?:.*/)?_).*|theme/.*)"
CONVENTIONS = {
    "next": NEXT, "nuxt": NUXT, "nuxt-nightly": NUXT, "nitro": NITRO, "nitropack": NITRO, "expo-router": r"(?:src/)?app/.*",
    "@sveltejs/kit": r"src/(?:(?:.*/)?\+[^/]+|(?:hooks(?:\.client|\.server)?|service-worker|instrumentation\.server|params)(?:/index)?|params/[^/]+)",
    "astro": r"src/(?:pages/(?!(?:.*/)?_).*|(?:middleware|actions)(?:/index)?|(?:content|live)\.config|content/config)",
    "gatsby": r"src/(?:pages|api)/.*|gatsby-(?:browser|ssr|node|config)", "@docusaurus/core": DOCUSAURUS,
    "@react-router/dev": REACT_ROUTER, "@remix-run/dev": REACT_ROUTER + "|" + FLAT_ROUTES, "@react-router/fs-routes": FLAT_ROUTES, "remix-flat-routes": FLAT_ROUTES,
    "@tanstack/react-start": TANSTACK, "@tanstack/solid-start": TANSTACK, "@solidjs/start": SOLID, "solid-start": SOLID,
    "@builder.io/qwik-city": QWIK, "@qwik.dev/router": QWIK, "vike": r"(?:.*/)?\+[^/]+",
    "wxt": r"(?:src/)?entrypoints/(?:[^/]+|[^/]+/index)",
    "plasmo": r"(?:src/)?(?:(?:popup|options|devtools|newtab|sidepanel|background|content|sandbox)(?:/index)?|(?:contents|tabs|sandboxes|background)/.*)",
    "@medusajs/medusa": MEDUSA, "@medusajs/framework": MEDUSA, "@strapi/strapi": r"src/(?:index|(?:api|extensions|middlewares|policies|plugins)/.*)|config/.*",
    "convex": r"(?:src/)?convex/.*", "@oclif/core": r"src/commands/.*", "vitepress": r"(?:.*/)?\.vitepress/theme/index|(?:.*/)?[^/]+\.(?:data|paths)",
    "wrangler": r"functions/.*",
}
CONVENTION_PATTERNS = {name: re.compile(pattern) for name, pattern in CONVENTIONS.items()}
# Loaded by their place without a package that says so; a name that starts with a dot is the settings of a tool
ALWAYS_LOADED_PATTERN = re.compile(r"(?:^|/)(?:\.(?:storybook|ladle)/[^/]+|supabase/functions/[^/]+/index|netlify/(?:edge-)?functions/.*|functions/(?:.*/)?_middleware|\.[^/]+)$")


def is_loaded_by_framework(path):
    stem, folder = ENDING_PATTERN.sub("", path), posixpath.dirname(path)
    if ALWAYS_LOADED_PATTERN.search(stem):
        return True
    package = script_modules().package_of_folder(folder)
    while package is not None:   # a part of a larger package may name its framework there
        inner = stem[len(package):].lstrip("/")
        if any(pattern.fullmatch(inner) for pattern in patterns_of(package)):
            return True
        package = script_modules().package_of_folder(posixpath.dirname(package)) if package else None
    return False


@functools.lru_cache(maxsize=None)
def patterns_of(package):
    settings = read_loose_json(joined_path(package, "package.json"))
    used = {name for key in ("dependencies", "devDependencies", "peerDependencies") if isinstance(settings.get(key), dict) for name in settings[key]}
    return [CONVENTION_PATTERNS[name] for name in sorted(used & CONVENTIONS.keys())]

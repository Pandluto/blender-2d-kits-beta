"""blender2dkits.glsl - custom GLSL shaders as layers (three.js ShaderMaterial, ShaderToy, raw Blender GLSL).

    from blender2dkits import core, glsl
    sc = core.new_scene('demo', 1, 30)
    glsl.glsl_layer('plasma', FRAGMENT, (0, 0, 1920, 1080), frames=(1, 30), uniforms={'speed': 2.0}, z=1)
    core.render(sc, range(1, 31), 'out')

The shader is run once per frame OFFSCREEN with Blender's `gpu` module (headless, `tools/run.py` / `blender -b`), the float result is
written to an 8-bit PNG (`bit_depth=16` for 16-bit, against banding in slow gradients) and the PNGs are shown as an ordinary
image-sequence layer (`sequence.sequence_layer`), so the layer composes with everything else: z, opacity, 16 blend modes, effects,
blur, masks, mattes, groups, rigs, save + reopen.

Using one as an overlay (a texture, glow or light over other layers) rather than a full-frame background: give it a SMALL `rect`, pick
`blend='screen'` / `'add'` (light) or `'multiply'` (shade) and a low `opacity`, and make the shader write its own alpha: three.js /
raw shaders keep the alpha they output, a ShaderToy `mainImage` has its alpha forced to 1 unless `keep_alpha=True` (then the
`fragColor.a` you write is kept). The result is a plain layer: `masks`, `effects`, `groups` and the matte machinery work on it.
Frames are cached on disk by hash of (converted source, uniform values at that frame, size, textures, output mode), see
`cache_dir()`; a second build with the same inputs renders nothing.

`convert(source, kind)` is the GLSL translator alone (pure Python, no Blender): it turns a three.js / ShaderToy fragment shader
into GLSL that `gpu.shader.create_from_info` accepts, with errors that name the line. See ``docs/reference/procedural/glsl.md``.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import struct
import tempfile
import zlib
from pathlib import Path

import numpy as np

from .primitives import srgb_encode as _srgb_encode

__all__ = ['convert', 'glsl_layer', 'Converted', 'GlslError', 'set_cache_dir', 'cache_dir', 'render_frame', 'shutdown', 'KINDS']

KINDS = ('threejs', 'shadertoy', 'raw', 'auto')
BAKE_VERSION = 1
OUTPUTS = ('srgb', 'linear')
BIT_DEPTHS = (8, 16)


class GlslError(ValueError):
    """A shader the converter or the GPU compiler rejects. `.line` is the 1-based line of the ORIGINAL source (or None)."""

    def __init__(self, message, line=None, text=None):
        self.line, self.text = line, text
        where = f'line {line}: ' if line else ''
        super().__init__(where + message + (f'\n    {text.strip()}' if text and text.strip() else ''))


# ================================================================== the converter

_TYPES = {'float': 'FLOAT', 'int': 'INT', 'bool': 'BOOL', 'vec2': 'VEC2', 'vec3': 'VEC3', 'vec4': 'VEC4',
          'ivec2': 'IVEC2', 'ivec3': 'IVEC3', 'ivec4': 'IVEC4'}
_LEN = {'float': 1, 'int': 1, 'bool': 1, 'vec2': 2, 'vec3': 3, 'vec4': 4, 'ivec2': 2, 'ivec3': 3, 'ivec4': 4}
_UNSUPPORTED = ('mat2', 'mat3', 'mat4', 'uint', 'uvec2', 'uvec3', 'uvec4', 'bvec2', 'bvec3', 'bvec4', 'samplerCube',
                'sampler3D', 'sampler2DArray', 'sampler2DShadow', 'isampler2D', 'usampler2D')

# names the layer fills in by itself (any kind): seconds, pixels, frame counter. The declared type decides the cast.
BUILTIN_UNIFORMS = {
    'time': 'time', 'uTime': 'time', 'iTime': 'time', 'u_time': 'time',
    'resolution': 'resolution', 'uResolution': 'resolution', 'iResolution': 'resolution', 'u_resolution': 'resolution',
    'frame': 'frame', 'uFrame': 'frame', 'iFrame': 'frame',
    'iTimeDelta': 'delta', 'iFrameRate': 'fps', 'iMouse': 'zero', 'iDate': 'zero', 'iSampleRate': 'rate',
}
_SHADERTOY_DECL = {'iTime': 'float', 'iTimeDelta': 'float', 'iFrame': 'int', 'iFrameRate': 'float',
                   'iResolution': 'vec3', 'iMouse': 'vec4', 'iDate': 'vec4', 'iSampleRate': 'float'}

_K2D_TEX = ('vec4 k2d_tex(sampler2D s, vec2 uv) { vec2 h = 0.5 / vec2(textureSize(s, 0)); '
            'return texture(s, clamp(uv, h, 1.0 - h)); }')

_ST = r'(?:^|(?<=[;}]))[ \t]*'            # a statement starts at a line start or right after ';' / '}' (one-line shaders)
_UNIFORM = re.compile(_ST + r'(?:layout\s*\([^)]*\)\s*)?uniform\s+(?:(?:highp|mediump|lowp)\s+)?(\w+)\s+([^;]+);', re.M)
_VARYING = re.compile(_ST + r'(varying|in)\s+(?:(?:highp|mediump|lowp)\s+)?(\w+)\s+(\w+)\s*;', re.M)
_OUTDECL = re.compile(_ST + r'(?:layout\s*\([^)]*\)\s*)?out\s+(?:(?:highp|mediump|lowp)\s+)?vec4\s+(\w+)\s*;', re.M)
_PRECISION = re.compile(_ST + r'precision\s+\w+\s+\w+\s*;', re.M)
_VERSION = re.compile(r'^[ \t]*#[ \t]*version\b[^\n]*', re.M)
_EXTENSION = re.compile(r'^[ \t]*#[ \t]*extension\b[^\n]*', re.M)
_INCLUDE = re.compile(r'^[ \t]*#[ \t]*include\b[^\n]*', re.M)


class Converted(str):
    """The converted fragment source (a `str`) plus what the runner needs.

    `.uniforms` = ``[(type, name)]`` push constants (declared by the shader or added for ShaderToy builtins),
    `.samplers` = sampler names (slot = index), `.out` = fragment output name, `.kind`, `.hash`, `.original` (your source),
    `.builtin` = ``{uniform name: what the layer fills in}``, `.prelude_lines` (lines the converter put before your code)."""
    uniforms: list
    samplers: list
    out: str
    kind: str
    hash: str
    original: str
    builtin: dict
    prelude_lines: int


def _blank_comments(src):
    """`src` with // and /* */ comments replaced by spaces (newlines kept), so regexes ignore commented code."""
    out, i, n = [], 0, len(src)
    while i < n:
        two = src[i:i + 2]
        if two == '//':
            j = src.find('\n', i)
            j = n if j < 0 else j
            out.append(' ' * (j - i))
            i = j
        elif two == '/*':
            j = src.find('*/', i + 2)
            j = n if j < 0 else j + 2
            out.append(re.sub(r'[^\n]', ' ', src[i:j]))
            i = j
        else:
            out.append(src[i])
            i += 1
    return ''.join(out)


def _blank(text, a, b):
    """Replace text[a:b] by spaces, keeping the newlines (line numbers of the rest do not move)."""
    return text[:a] + re.sub(r'[^\n]', ' ', text[a:b]) + text[b:]


def _line_of(text, pos):
    return text.count('\n', 0, pos) + 1


def _line_text(src, line):
    lines = src.split('\n')
    return lines[line - 1] if 0 < line <= len(lines) else ''


def convert(source, kind='threejs', keep_alpha=False):
    """Translate a fragment shader into GLSL the Blender `gpu` module accepts. Returns a `Converted` (a `str`).

    kind='threejs'  : a three.js ShaderMaterial fragment shader (`varying vec2 vUv`, `gl_FragColor`, `texture2D`, `uniform ...`).
    kind='shadertoy': a ShaderToy image shader (`void mainImage(out vec4, in vec2)`); `iTime`, `iResolution` (vec3), `iFrame`,
                      `iTimeDelta`, `iFrameRate`, `iMouse`/`iDate` (zeros), `iChannel0..3`, `iChannelResolution[]`. The output
                      alpha is forced to 1 (ShaderToy ignores it) unless `keep_alpha=True`.
    kind='raw'      : Blender-ready GLSL (`fragColor` output, `vUv` input, `texture`): only the `uniform` declarations are lifted
                      out (the runner declares them through the create-info), nothing else is rewritten.
    kind='auto'     : 'shadertoy' when the source defines `mainImage`, else 'threejs'.

    What is changed for 'threejs' (the nine replacements of docs/notes/threejs.md): (1) `uniform <type> x;` removed (the
    runner declares push constants); (2) `uniform sampler2D s;` removed (sampler slots); (3) `varying vec2 vUv;` removed, the
    name is an alias of the interface `k2d_uv` (any vec2 varying name works, `uv`, `vUv`, `v_uv`...); (4) `gl_FragColor` ->
    the output `k2d_out`; (5) `texture2D(` -> `texture(`, here (6) `k2d_tex(` = texture() with the uv clamped half a texel inside
    0..1, i.e. three.js' default CLAMP_TO_EDGE (Blender binds REPEAT); (7) `precision ...;` removed; (8) `#version` removed;
    (9, in the runner) input images are loaded as raw code values. Also: `#extension` lines removed, `texture2DLod` ->
    `textureLod`, GLSL3 `out vec4 name;` declarations map to the output. Lines are blanked, not deleted, so the line numbers of
    your own code stay the same inside the converted text (plus `.prelude_lines` at the top).

    Raises `GlslError` (with `.line`) for what cannot be done: array / matrix / uint uniforms, uniform initialisers, non-vec2
    varyings, `#include <chunks>`, a shader that never writes a colour, a missing `main` / `mainImage`."""
    if kind not in KINDS:
        raise ValueError(f'kind must be one of {KINDS}, not {kind!r}')
    if isinstance(source, Path):
        source = source.read_text(encoding='utf8')
    if not isinstance(source, str) or not source.strip():
        raise GlslError('empty shader source')
    source = source.replace('\r\n', '\n').replace('\r', '\n')
    code = _blank_comments(source)
    if kind == 'auto':
        kind = 'shadertoy' if re.search(r'\bvoid\s+mainImage\s*\(', code) else 'threejs'
    text = source
    uniforms, samplers, builtin = [], [], {}
    uv_names, out_alias = [], None

    def take(rx, handler):
        nonlocal text, code
        for m in list(rx.finditer(code))[::-1]:
            handler(m)
            text = _blank(text, m.start(), m.end())
            code = _blank(code, m.start(), m.end())

    # --- #include / #version / #extension / precision
    m = _INCLUDE.search(code)
    if m:
        ln = _line_of(code, m.start())
        raise GlslError("'#include' (three.js shader chunks) is not supported: paste the chunk's code into the shader",
                        ln, _line_text(source, ln))
    take(_VERSION, lambda m: None)
    take(_EXTENSION, lambda m: None)
    take(_PRECISION, lambda m: None)

    # --- uniforms (all kinds): lifted out into push constants / samplers. Collected in source order.
    found = []

    def uni(m):
        ln = _line_of(code, m.start())
        typ, rest = m.group(1), m.group(2)
        if typ in _UNSUPPORTED:
            raise GlslError(f"uniform type '{typ}' is not supported (float, int, bool, vec2-4, ivec2-4, sampler2D only)",
                            ln, _line_text(source, ln))
        if typ != 'sampler2D' and typ not in _TYPES:
            raise GlslError(f"unknown uniform type '{typ}'", ln, _line_text(source, ln))
        for part in rest.split(','):
            part = part.strip()
            if '=' in part:
                raise GlslError('uniform initialisers are not supported; pass the value in uniforms={...}', ln,
                                _line_text(source, ln))
            if '[' in part:
                raise GlslError('array uniforms are not supported (untested): declare scalars or vecN, or compute the table '
                                'in the shader', ln, _line_text(source, ln))
            if not re.fullmatch(r'\w+', part):
                raise GlslError(f"cannot parse uniform declaration '{part}'", ln, _line_text(source, ln))
            found.append((m.start(), typ, part))

    take(_UNIFORM, uni)
    for _, typ, name in sorted(found):
        if typ == 'sampler2D':
            samplers.append(name)
        else:
            uniforms.append((typ, name))
            if name in BUILTIN_UNIFORMS:
                builtin[name] = BUILTIN_UNIFORMS[name]

    prelude = []
    out_name = 'fragColor' if kind == 'raw' else 'k2d_out'

    if kind == 'threejs':
        def var(m):
            ln = _line_of(code, m.start())
            if m.group(2) != 'vec2':
                raise GlslError(f"varying '{m.group(2)} {m.group(3)}' is not available: a layer is a flat picture, only "
                                f"'vec2' uv varyings exist (vUv / uv)", ln, _line_text(source, ln))
            uv_names.append(m.group(3))
        take(_VARYING, var)

        def outd(m):
            nonlocal out_alias
            out_alias = m.group(1)
        take(_OUTDECL, outd)
        if not re.search(r'\bvoid\s+main\s*\(', code):
            raise GlslError("no 'void main()' found")
        if not re.search(r'\bgl_FragColor\b', code) and not out_alias:
            raise GlslError("the shader never writes 'gl_FragColor'")
        for nm in uv_names:
            prelude.append(f'#define {nm} k2d_uv')
        if out_alias:
            prelude.append(f'#define {out_alias} {out_name}')
        if re.search(r'\btexture2D\s*\(', code):
            prelude.append(_K2D_TEX)
        text = re.sub(r'\bgl_FragColor\b', out_name, text)
        text = re.sub(r'\btexture2DLod\s*\(', 'textureLod(', text)
        if re.search(r'\btexture2DProj\w*\s*\(|\btextureCube\w*\s*\(', code):
            m = re.search(r'\btexture2DProj\w*\s*\(|\btextureCube\w*\s*\(', code)
            ln = _line_of(code, m.start())
            raise GlslError('texture2DProj / textureCube are not supported', ln, _line_text(source, ln))
        text = re.sub(r'\btexture2D\s*\(', 'k2d_tex(', text)
        iface = 'k2d_uv'
    elif kind == 'shadertoy':
        if not re.search(r'\bvoid\s+mainImage\s*\(', code):
            raise GlslError("no 'void mainImage(out vec4 fragColor, in vec2 fragCoord)' found")
        if re.search(r'\bvoid\s+main\s*\(', code):
            m = re.search(r'\bvoid\s+main\s*\(', code)
            ln = _line_of(code, m.start())
            raise GlslError("a ShaderToy shader defines mainImage, not main()", ln, _line_text(source, ln))
        prelude.append('#define HW_PERFORMANCE 1')
        for nm, typ in _SHADERTOY_DECL.items():
            if re.search(rf'\b{nm}\b', code) and nm not in [u[1] for u in uniforms]:
                uniforms.append((typ, nm))
                builtin[nm] = BUILTIN_UNIFORMS[nm]
        used_ch = [i for i in range(4) if re.search(rf'\biChannel{i}\b', code) and f'iChannel{i}' not in samplers]
        samplers.extend(f'iChannel{i}' for i in used_ch)
        chres = bool(re.search(r'\biChannelResolution\b', code))
        if chres:
            for i in range(4):
                if f'iChannel{i}' not in samplers:
                    samplers.append(f'iChannel{i}')
            prelude.append('vec3 iChannelResolution[4];')
        res = [i for i in range(4) if f'iChannel{i}' in samplers]
        setup = ''.join(f'iChannelResolution[{i}] = vec3(vec2(textureSize(iChannel{i}, 0)), 1.0); ' for i in res) if chres else ''
        iface = 'k2d_uv'
        tail = ('\nvoid main() { ' + setup + 'vec4 k2d_c = vec4(0.0, 0.0, 0.0, 1.0); mainImage(k2d_c, gl_FragCoord.xy); '
                + ('k2d_out = k2d_c; }' if keep_alpha else 'k2d_out = vec4(k2d_c.rgb, 1.0); }'))
        text = text + tail
    else:                                   # raw
        if not re.search(r'\bvoid\s+main\s*\(', code):
            raise GlslError("no 'void main()' found")
        iface = 'vUv'
    # any builtin (time, resolution...) with a name the layer knows is filled in; the rest must come from uniforms=
    pre = '\n'.join(prelude)
    full = (pre + '\n' if pre else '') + text
    c = Converted(full)
    c.uniforms, c.samplers, c.out, c.kind = uniforms, samplers, out_name, kind
    c.original, c.builtin, c.prelude_lines = source, builtin, (pre.count('\n') + 1 if pre else 0)
    c.iface = iface
    c.hash = hashlib.sha1(json.dumps([BAKE_VERSION, kind, full, uniforms, samplers, out_name, iface]).encode()).hexdigest()
    return c


# ================================================================== running a shader (gpu module)

_inited = False
_passes = {}
_offscreens = {}


def _init():
    global _inited
    if not _inited:
        import gpu
        gpu.init()                      # needed in background mode (about 0.3 s once)
        _inited = True


class _Capture:
    """Capture what native code prints to stdout / stderr (the GPU compiler writes its log there)."""

    def __enter__(self):
        import sys
        sys.stdout.flush()
        sys.stderr.flush()
        self.f = tempfile.TemporaryFile(mode='w+b')
        self.saved = [os.dup(1), os.dup(2)]
        os.dup2(self.f.fileno(), 1)
        os.dup2(self.f.fileno(), 2)
        return self

    def __exit__(self, *a):
        import sys
        sys.stdout.flush()
        sys.stderr.flush()
        os.dup2(self.saved[0], 1)
        os.dup2(self.saved[1], 2)
        for fd in self.saved:
            os.close(fd)
        self.f.seek(0)
        self.log = self.f.read().decode('utf8', 'replace')
        self.f.close()


def _compile_error(conv, log, exc):
    """Build a GlslError from the GPU compiler's log, mapping a reported line back to the user's source when possible."""
    lines = [ln.rstrip() for ln in log.splitlines() if ln.strip()]
    err = [ln for ln in lines if re.search(r'error|warning|undeclared|syntax', ln, re.I)] or lines
    msg = 'the GPU shader compiler rejected the converted shader'
    line = None
    for ln in err:
        m = re.search(r'(?:\b\d+[:(]|:)(\d+)[:)]', ln)
        if m:
            reported = int(m.group(1))
            line = _map_line(conv, reported)
            if line:
                break
    detail = '\n'.join('    ' + ln for ln in err[:8])
    e = GlslError(msg + (f' ({exc})' if exc else '') + ('\n' + detail if detail else ''), line,
                  _line_text(conv.original, line) if line else None)
    e.log = log
    return e


_header_cache = {}


def _map_line(conv, reported):
    """Compiler line number (counts Blender's own header) -> line of the user's source, or None."""
    off = _header_cache.get('off')
    if off is None:
        off = _probe_header_offset()
        _header_cache['off'] = off
    if off is None:
        return None
    line = reported - off - conv.prelude_lines
    n = conv.original.count('\n') + 1
    return line if 1 <= line <= n else None


def _probe_header_offset():
    """Lines Blender adds before the fragment source: compile a shader with an error on its line 1 and read the line."""
    try:
        import gpu
        iface = gpu.types.GPUStageInterfaceInfo('k2d_probe')
        iface.smooth('VEC2', 'vUv')
        sh = gpu.types.GPUShaderCreateInfo()
        sh.vertex_in(0, 'VEC2', 'pos')
        sh.vertex_out(iface)
        sh.fragment_out(0, 'VEC4', 'fragColor')
        sh.vertex_source('void main(){ vUv = pos * 0.5 + 0.5; gl_Position = vec4(pos, 0.0, 1.0); }')
        sh.fragment_source('void main() { fragColor = k2d_probe_undeclared; }')
        with _Capture() as cap:
            try:
                gpu.shader.create_from_info(sh)
            except Exception:
                pass
        for ln in cap.log.splitlines():
            m = re.search(r'(?:\b\d+[:(]|:)(\d+)[:)]', ln)
            if m:
                return int(m.group(1)) - 1            # the error is on user line 1
    except Exception:
        pass
    return None


class _Pass:
    def __init__(self, conv):
        import gpu
        from gpu_extras.batch import batch_for_shader
        _init()
        iface = gpu.types.GPUStageInterfaceInfo('k2d_iface')
        iface.smooth('VEC2', conv.iface)
        sh = gpu.types.GPUShaderCreateInfo()
        sh.vertex_in(0, 'VEC2', 'pos')
        sh.vertex_out(iface)
        sh.fragment_out(0, 'VEC4', conv.out)
        for i, n in enumerate(conv.samplers):
            sh.sampler(i, 'FLOAT_2D', n)
        self.types = {}
        for t, n in conv.uniforms:
            sh.push_constant(_TYPES[t], n)
            self.types[n] = t
        sh.vertex_source(f'void main(){{ {conv.iface} = pos * 0.5 + 0.5; gl_Position = vec4(pos, 0.0, 1.0); }}')
        sh.fragment_source(str(conv))
        with _Capture() as cap:
            try:
                self.shader = gpu.shader.create_from_info(sh)
                exc = None
            except Exception as e:                  # RuntimeError('Shader Compile Error, see console')
                self.shader, exc = None, e
        if self.shader is None:
            raise _compile_error(conv, cap.log, exc)
        self.batch = batch_for_shader(self.shader, 'TRI_FAN', {'pos': ((-1, -1), (1, -1), (1, 1), (-1, 1))})
        self.samplers = list(conv.samplers)

    def draw(self, w, h, textures, values):
        import gpu
        off = _offscreens.get((w, h))
        if off is None:
            off = _offscreens[(w, h)] = gpu.types.GPUOffScreen(w, h, format='RGBA32F')
        with off.bind():
            fb = gpu.state.active_framebuffer_get()
            fb.clear(color=(0, 0, 0, 0))
            self.shader.bind()
            for n in self.samplers:
                self.shader.uniform_sampler(n, textures[n])
            for n, v in values.items():
                t = self.types[n]
                if t == 'float':
                    self.shader.uniform_float(n, float(v))
                elif t == 'int':
                    self.shader.uniform_int(n, int(v))
                elif t == 'bool':
                    self.shader.uniform_bool(n, bool(v))
                elif t.startswith('ivec'):
                    self.shader.uniform_int(n, tuple(int(x) for x in v))
                else:
                    self.shader.uniform_float(n, tuple(float(x) for x in v))
            self.batch.draw(self.shader)
            buf = fb.read_color(0, 0, w, h, 4, 0, 'FLOAT')
        return np.array(buf, dtype=np.float32).reshape(h, w, 4)       # row 0 = BOTTOM of the picture


def shutdown():
    """Free the GPU objects this module holds (offscreen buffers, compiled shaders). Blender can crash on exit when a headless
    script leaves them alive; this is registered with `atexit` and a script may call it as its last line."""
    import gc
    for off in list(_offscreens.values()):
        try:
            off.free()
        except Exception:                         # noqa: BLE001
            pass
    _offscreens.clear()
    _passes.clear()
    gc.collect()


import atexit
atexit.register(shutdown)


def _get_pass(conv):
    p = _passes.get(conv.hash)
    if p is None:
        p = _passes[conv.hash] = _Pass(conv)
    return p


def _texture(arr_top_first):
    """RGBA float32 (H, W, 4) 0..1, row 0 = top -> GPUTexture (exact floats, no colour management)."""
    import gpu
    _init()
    a = np.ascontiguousarray(arr_top_first[::-1], dtype=np.float32)
    h, w, _ = a.shape
    return gpu.types.GPUTexture((w, h), format='RGBA32F', data=gpu.types.Buffer('FLOAT', (h, w, 4), a))


def _load_texture_array(spec):
    """path / (H, W, 3|4) array of 0..255 code values (row 0 top) -> ((H, W, 4) float 0..1, hash)."""
    if isinstance(spec, (str, Path)):
        from . import core
        p = Path(spec)
        if not p.is_file():
            raise FileNotFoundError(f'texture not found: {p}')
        a = core.pixels(str(p), alpha=True)
        h = hashlib.sha1(p.read_bytes()).hexdigest()
    elif isinstance(spec, np.ndarray):
        a = np.asarray(spec, dtype=np.float64)
        if a.ndim != 3 or a.shape[2] not in (3, 4):
            raise ValueError('a texture array must be (H, W, 3) or (H, W, 4)')
        if a.shape[2] == 3:
            a = np.concatenate([a, np.full(a.shape[:2] + (1,), 255.0)], 2)
        h = hashlib.sha1(np.ascontiguousarray(a, dtype=np.float32).tobytes() + str(a.shape).encode()).hexdigest()
    else:
        raise TypeError('textures={name: path or (H, W, 3|4) numpy array of 0..255 code values}; to use a layer as a texture, '
                        'render it to a PNG first (core.render) and pass the path')
    return (a / 255.0).astype(np.float32), h


# ================================================================== uniform values per frame

def _is_table(v):
    return isinstance(v, dict)


def _lerp(a, b, t):
    if isinstance(a, (tuple, list)):
        return tuple(x + (y - x) * t for x, y in zip(a, b))
    return a + (b - a) * t


def eval_uniform(spec, frame, interpolation='CONSTANT'):
    """Value of a uniform spec at `frame`: a number / tuple (constant), a `{frame: value}` table (hold before the first key;
    CONSTANT = the latest key at or before `frame`, LINEAR = interpolate), or a callable `f(frame) -> value`."""
    if callable(spec):
        return spec(frame)
    if _is_table(spec):
        items = sorted((float(k), v) for k, v in spec.items())
        if not items:
            raise ValueError('empty uniform table')
        if frame <= items[0][0]:
            return items[0][1]
        if frame >= items[-1][0]:
            return items[-1][1]
        for (f0, v0), (f1, v1) in zip(items, items[1:]):
            if f0 <= frame < f1:
                if interpolation == 'LINEAR':
                    return _lerp(v0, v1, (frame - f0) / (f1 - f0))
                return v0
    return spec


def _fit(name, typ, value):
    """Check / normalise one uniform value for its declared type."""
    n = _LEN[typ]
    if isinstance(value, (list, tuple, np.ndarray)):
        vals = tuple(float(x) if typ.startswith('vec') or typ == 'float' else int(x) for x in value)
    else:
        vals = (float(value) if typ.startswith('vec') or typ == 'float' else int(value),)
    if len(vals) == 1 and n > 1:
        vals = vals * n                     # a scalar fills a vector
    if len(vals) != n:
        raise GlslError(f"uniform '{name}' is {typ}: needs {n} number(s), got {len(vals)}")
    if any(isinstance(x, float) and not np.isfinite(x) for x in vals):
        raise GlslError(f"uniform '{name}' has a NaN / inf value")
    return vals[0] if n == 1 else vals


def _builtin_value(kind, typ, frame, start, fps, w, h):
    if kind == 'time':
        return (frame - start) / fps
    if kind == 'resolution':
        return (float(w), float(h)) if typ == 'vec2' else (float(w), float(h), 1.0)
    if kind == 'frame':
        return frame - start
    if kind == 'delta':
        return 1.0 / fps
    if kind == 'fps':
        return float(fps)
    if kind == 'rate':
        return 44100.0
    if kind == 'zero':
        return (0.0,) * _LEN[typ]
    raise AssertionError(kind)


# ================================================================== cache + PNG

_cache_dir = None


def set_cache_dir(path):
    """Folder of the baked-frame cache. Default: ``$BLENDER2DKITS_GLSL_CACHE`` or ``<temp>/blender2dkits_glsl``. Put it next to
    the .blend when the .blend must stay valid after the temp folder is cleaned (the layer's images are referenced by path)."""
    global _cache_dir
    _cache_dir = Path(path) if path else None


def cache_dir():
    d = _cache_dir or Path(os.environ.get('BLENDER2DKITS_GLSL_CACHE') or Path(tempfile.gettempdir()) / 'blender2dkits_glsl')
    d.mkdir(parents=True, exist_ok=True)
    return d


def _write_png(path, rgba):
    """8- or 16-bit RGBA PNG (by the array dtype uint8 / uint16), straight alpha, no colour chunks (raw code values).
    rgba: (H, W, 4), row 0 = top."""
    h, w, _ = rgba.shape
    depth = 16 if rgba.dtype == np.uint16 else 8
    rows = rgba.astype('>u2').view(np.uint8).reshape(h, w * 8) if depth == 16 else rgba.reshape(h, w * 4)
    raw = np.concatenate([np.zeros((h, 1), np.uint8), rows], 1).tobytes()

    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xFFFFFFFF)
    png = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, depth, 6, 0, 0, 0))
           + chunk(b'IDAT', zlib.compress(raw, 4)) + chunk(b'IEND', b''))
    tmp = Path(str(path) + '.tmp')
    tmp.write_bytes(png)
    os.replace(tmp, path)


def _encode(rgba_bottom_first, output, bit_depth=8):
    """float RGBA (row 0 = bottom, as read back) -> uint8 (uint16 for `bit_depth=16`), row 0 = top. `output='linear'`: sRGB-encode
    the colour."""
    a = np.clip(rgba_bottom_first[::-1], 0.0, 1.0).astype(np.float64)
    if output == 'linear':
        a[..., :3] = _srgb_encode(a[..., :3])
    if bit_depth == 16:
        return np.rint(a * 65535.0).astype(np.uint16)
    return np.rint(a * 255.0).astype(np.uint8)


def _frames_list(frames, scene):
    from . import core
    return core.frame_list(frames, scene)


# ================================================================== the layer

def render_frame(conv, w, h, values, textures=None, output='srgb', bit_depth=8):
    """Run a converted shader once and return the uint8 (uint16 for bit_depth=16) RGBA picture (row 0 = top). `values` = {uniform: value} for every
    declared uniform (no builtins are added); `textures` = {sampler: (H, W, 4) float 0..1 array, row 0 top}.
    For tests and one-off use; `glsl_layer` is the normal entry."""
    if bit_depth not in BIT_DEPTHS:
        raise ValueError(f'bit_depth must be one of {BIT_DEPTHS} (got {bit_depth!r})')
    p = _get_pass(conv)
    tex = {n: _texture(a) for n, a in (textures or {}).items()}
    missing = [n for n in conv.samplers if n not in tex]
    if missing:
        black = np.zeros((1, 1, 4), np.float32)
        black[..., 3] = 1.0
        for n in missing:
            tex[n] = _texture(black)
    vals = {n: _fit(n, p.types[n], v) for n, v in values.items()}
    return _encode(p.draw(w, h, tex, vals), output, bit_depth)


def glsl_layer(name, source, rect, frames=None, uniforms=None, textures=None, kind='auto', z=1, opacity=1.0, blend='normal',
               effects=None, collection=None, blur=None, soft=None, pixelate=None, size=None, output='srgb',
               keep_alpha=False, start_frame=None, interpolation='CONSTANT', bit_depth=8):
    """A layer whose picture is a GLSL fragment shader, rendered per frame and shown as an image sequence.

    OVERLAY USE: the layer is opaque unless the shader writes alpha (a ShaderToy `mainImage` has alpha forced to 1 unless `keep_alpha=True`),
    and `blend='normal'` over a full-frame `rect` covers everything below it. To lay a shader over other layers give a small `rect`, a
    `blend` ('screen' / 'add' for light, 'multiply' for shade) and a low `opacity`, and let the shader write its alpha.

    name, rect=(x, y, w, h) px (top-left origin, the picture is stretched to it), z, opacity, blend, effects, collection, blur,
    soft, pixelate: as every core layer.
    source     : fragment shader text (or a `pathlib.Path`), see `convert` for the three kinds. kind='auto' picks ShaderToy when
                 the source defines `mainImage`.
    frames     : None = the scene's frame range; an int; `(first, last)` inclusive range; or a list / range of scene frames.
                 Frames outside it are hidden.
    uniforms   : {name: value} for every `uniform` the shader declares that the layer does not fill in. A value is a number, a
                 tuple (vecN; a scalar fills a vector), a table `{frame: value}` (hold before the first key; hard cuts, or
                 `interpolation='LINEAR'`), or a function `f(scene_frame) -> value`. Passing a name the shader does not declare
                 raises. Filled in by the layer unless you pass them: `time` / `uTime` / `iTime` = seconds since `start_frame`,
                 `resolution` / `uResolution` / `iResolution` = render size in px, `frame` / `uFrame` / `iFrame`.
    textures   : {sampler name: png path or (H, W, 3|4) array of 0..255 code values, row 0 top}. Loaded as raw code values
                 (no colour decoding), straight alpha, upright (uv (0, 0) = bottom-left of the picture, like three.js flipY).
    size       : render size (w, h) in px when it should differ from the rect (the PNG is then scaled to the rect); default the
                 rect's size, which gives 1:1 pixels.
    output     : 'srgb' (default): the shader's colour is CSS code values 0..1 and is written as is (3-channel x 255, rounded).
                 'linear': the shader works in linear light; it is sRGB-encoded (exact formula) before writing.
    start_frame: scene frame at which `time` is 0 and `frame` is 0 (default: the first of `frames`).
    keep_alpha : ShaderToy only: keep the alpha `mainImage` writes (default False = alpha 1). three.js / raw shaders always keep theirs.
                 The picture is straight (not premultiplied) alpha: write colour and alpha the way a PNG holds them.
    bit_depth  : 8 (default) or 16: bits per channel of the cached PNGs. 8 bits band in slow, dark gradients (fog, glow falloff, vignettes);
                 16 removes it at about twice the cache size. Both are shown as raw code values.
    Returns a `core.Layer` (kind 'glsl', `k2d_source` = JSON of these parameters + the shader text); `layer.bake` =
    ``{'folder', 'rendered', 'cached', 'frames'}``."""
    import bpy
    from . import core, sequence
    if output not in OUTPUTS:
        raise ValueError(f'output must be one of {OUTPUTS}')
    if bit_depth not in BIT_DEPTHS:
        raise ValueError(f'bit_depth must be one of {BIT_DEPTHS} (got {bit_depth!r})')
    sc = bpy.context.scene
    conv = convert(source, kind, keep_alpha=keep_alpha)
    fr = _frames_list(frames, sc)
    first = start_frame if start_frame is not None else fr[0]
    fps = sc.render.fps / (sc.render.fps_base or 1.0)
    x, y, rw, rh = rect
    w, h = (int(round(s)) for s in (size or (rw, rh)))
    if w < 1 or h < 1:
        raise ValueError('size / rect must be at least 1 px')
    uniforms = dict(uniforms or {})
    declared = {n: t for t, n in conv.uniforms}
    for n in uniforms:
        if n not in declared:
            raise GlslError(f"uniforms has '{n}' but the shader declares no such uniform "
                            f"(declared: {', '.join(sorted(declared)) or 'none'})")
    for n, t in declared.items():
        if n not in uniforms and n not in conv.builtin:
            raise GlslError(f"uniform '{n}' ({t}) has no value: pass uniforms={{'{n}': ...}}")
    textures = dict(textures or {})
    for n in textures:
        if n not in conv.samplers:
            raise GlslError(f"textures has '{n}' but the shader declares no such sampler "
                            f"(declared: {', '.join(conv.samplers) or 'none'})")
    arrays = {n: _load_texture_array(s) for n, s in textures.items()}
    if conv.kind != 'shadertoy':
        for n in conv.samplers:
            if n not in arrays:
                raise GlslError(f"sampler '{n}' has no image: pass textures={{'{n}': 'file.png'}}")
    tex_hash = {n: hh for n, (_, hh) in arrays.items()}

    # per-frame keys
    keys = {}
    values = {}
    for f in fr:
        v = {}
        for n, t in declared.items():
            if n in uniforms:
                v[n] = _fit(n, t, eval_uniform(uniforms[n], f, interpolation))
            else:
                v[n] = _fit(n, t, _builtin_value(conv.builtin[n], t, f, first, fps, w, h))
        values[f] = v
        key_in = [conv.hash, w, h, output, tex_hash, sorted(v.items())]
        if bit_depth != 8:                         # an 8-bit key stays what it was: old caches are still valid
            key_in.append(bit_depth)
        keys[f] = hashlib.sha1(json.dumps(key_in, default=list).encode()).hexdigest()
    root = cache_dir()
    objs = root / 'objects'
    objs.mkdir(exist_ok=True)
    layer_id = hashlib.sha1(json.dumps(sorted(keys.items())).encode()).hexdigest()[:20]
    folder = root / f'seq_{layer_id}'
    folder.mkdir(exist_ok=True)
    rendered = cached = 0
    gpu_tex = None
    for f in fr:
        target = folder / f'F{f:04d}.png'
        if target.is_file():
            cached += 1
            continue
        obj_png = objs / f'{keys[f]}.png'
        if obj_png.is_file():
            cached += 1
        else:
            if gpu_tex is None:
                gpu_tex = {n: _texture(a) for n, (a, _) in arrays.items()}
                p = _get_pass(conv)
                for n in conv.samplers:
                    if n not in gpu_tex:           # ShaderToy: an unbound iChannel reads black
                        black = np.zeros((1, 1, 4), np.float32)
                        black[..., 3] = 1.0
                        gpu_tex[n] = _texture(black)
            p = _get_pass(conv)
            _write_png(obj_png, _encode(p.draw(w, h, gpu_tex, values[f]), output, bit_depth))
            rendered += 1
        try:
            os.link(obj_png, target)
        except OSError:
            import shutil
            shutil.copyfile(obj_png, target)

    layer = sequence.sequence_layer(name, str(folder / 'F%04d.png'), rect, z, start_frame=fr[0], hold='hide', opacity=opacity,
                                    blend=blend, blur=blur, soft=soft, numbers=(fr[0], fr[-1]), effects=effects,
                                    frame_range=None, collection=collection)
    if pixelate:
        core.set_pixelate(layer, pixelate)

    def spec_json(v):
        if callable(v):
            return {'callable': getattr(v, '__name__', 'f')}
        if _is_table(v):
            return {str(k): (list(x) if isinstance(x, (tuple, list)) else x) for k, x in sorted(v.items())}
        return list(v) if isinstance(v, (tuple, list)) else v

    src = {'kind': conv.kind, 'source_hash': hashlib.sha1(conv.original.encode()).hexdigest(), 'source': conv.original,
           'uniforms': {n: spec_json(v) for n, v in uniforms.items()}, 'interpolation': interpolation,
           'textures': {n: (str(s) if isinstance(s, (str, Path)) else 'array:' + tex_hash[n][:12]) for n, s in textures.items()},
           'size': [w, h], 'output': output, 'bit_depth': bit_depth, 'frames': [fr[0], fr[-1]], 'start_frame': first, 'fps': fps,
           'keep_alpha': bool(keep_alpha), 'cache': str(folder)}
    layer.obj['k2d_kind'] = 'glsl'
    layer.obj['k2d_source'] = json.dumps(src)
    layer.bake = {'folder': str(folder), 'rendered': rendered, 'cached': cached, 'frames': len(fr)}
    return layer

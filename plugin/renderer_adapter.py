"""Small, checked fixes for the pinned 3Dmol renderer's resize lifecycle and lighting."""


def resize_safe_renderer(source: str) -> str:
    """Reuse GPU objects and avoid assigning unchanged canvas dimensions.

    Assigning canvas.width/height clears its drawing buffer, even when the value
    is unchanged. Upstream updateSize also calls setSize twice. Framebuffer
    storage is already resized by setFrameBuffer at draw time, so its object
    handles and shader programs should be initialized only once per renderer.
    """
    replacements = [
        ('window.addEventListener("resize",this.resize.bind(this))',
         'this.config.manualResize||window.addEventListener("resize",this.resize.bind(this))'),
        ('void 0!==window.ResizeObserver&&(this.divwatcher=',
         '!this.config.manualResize&&void 0!==window.ResizeObserver&&(this.divwatcher='),
        ('updateSize(){this.renderer.setSize(this.WIDTH,this.HEIGHT),this.ASPECT=',
         'updateSize(){this.ASPECT='),
        ('this._canvas.width=e*this.devicePixelRatio,this._canvas.height=t*this.devicePixelRatio,',
         'this._canvas.width!==Math.floor(e*this.devicePixelRatio)&&(this._canvas.width=Math.floor(e*this.devicePixelRatio)),this._canvas.height!==Math.floor(t*this.devicePixelRatio)&&(this._canvas.height=Math.floor(t*this.devicePixelRatio)),'),
        ('initFrameBuffer(){if(this.isWebGL1())return;',
         'initFrameBuffer(){if(this.isWebGL1()||this._fb)return;'),
    ]
    for old, new in replacements:
        if source.count(old) != 1:
            raise ValueError("Pinned renderer changed; review resize adapter before updating")
        source = source.replace(old, new)
    return source


def transparent_renderer(source: str) -> str:
    """Keep a single linear alpha and premultiplied RGB through the final blit.

    The pinned Lambert fragment shaders multiply material opacity twice.
    Their blended framebuffer is already premultiplied. Blending the screen
    quad once more turns a translucent colored surface into a gray silhouette.
    WebGL1 skips the blit and uses the same premultiplied canvas convention.
    """
    opacity = "gl_FragColor = vec4( vec3 ( 1.0 ), opacity );"
    context = "preserveDrawingBuffer:!0,premultipliedAlpha:!1,containerWidth:"
    screen = "this._gl.useProgram(this._screenshader),"
    if source.count(opacity) != 3 or source.count(context) != 1 or source.count(screen) != 1:
        raise ValueError("Pinned renderer changed; review mesh opacity and framebuffer composition")
    return (source.replace(opacity, "gl_FragColor = vec4( 1.0 );")
            .replace(context, context.replace("Alpha:!1", "Alpha:!0"))
            .replace(screen, "this.setBlending(!1)," + screen))


def lighting_renderer(source: str) -> str:
    """Use the same camera-space fill on atom, bond and cartoon materials.

    Supply lighting and material uniforms through 3Dmol's own loader. The
    offscreen export renderer can then keep a different frozen scene, and
    the existing SHADED pass still handles optional ambient occlusion.
    """
    init = "e.uniforms=pe.clone(a.uniforms),"
    upload = "this.loadMaterialUniforms(l,h)"
    sphere = (r"float dotProduct = dot( norm, vLight );\n"
              r"    vec3 directionalLightWeighting = vec3( max( dotProduct, 0.0 ) );\n"
              r"    vec3 vLight = directionalLightColor[ 0 ] * directionalLightWeighting;\n"
              r"    vec3 color = vLight*vColor;")
    stick = (r"float dotProduct = dot( norm, vLight );\n"
             r"    vec3 light = vec3( max( dotProduct, 0.0 ) );\n"
             r"    color *= light;")
    import json
    from pathlib import Path

    # Stage the GLSL as an inline string. No network requests or shader variants.
    code = json.dumps((Path(__file__).parent / "web/materials.glsl").read_text(encoding="utf-8"))
    shading = "color = lensShade(color, norm, normalize(vLight));"
    replacements = [
        (init, init + '("sphereimposter"===s||"stickimposter"===s||s.startsWith("lambert")||s==="instanced")&&('
         f'e.fragmentShader={code}+e.fragmentShader,'
         'e.uniforms.atomLight={type:"f4",value:[]},e.uniforms.lensFinish={type:"f",value:0}),'),
        (upload, 'h.atomLight&&(h.atomLight.value=this.atomLight,'
         'h.lensFinish.value=n.geometry?.lensFinish||this.lensFinish||0),' + upload),
        # Shaded clones of line materials drop the unit cell in the AO pass.
        ("(this._AOEnabled||e.hasAO)&&(e.opaqueShaded=",
         "((this._AOEnabled&&r.imposter)||e.hasAO)&&(e.opaqueShaded="),
        ("gl_FragColor.xyz *= vLightBack;", "gl_FragColor.xyz *= vec3(atomLight.x) + atomLight.y * vLightBack;"),
        (sphere, "vec3 color = vColor; " + shading),
        (stick, shading),
    ]
    for old, new in replacements:
        if source.count(old) != 1:
            raise ValueError("Pinned renderer changed; review lighting adapter before updating")
        source = source.replace(old, new)
    # Carry smooth normals for the three Lambert variants, including the
    # WebGL1 mesh fallback. Leave all legacy presets on their original path.
    front = "gl_FragColor.xyz *= vLightFront;"
    varyings = "varying vec3 vLightFront;"
    direction = "vec3 dirVector = normalize( lDirection.xyz );"
    meshes = [
        (front, "gl_FragColor.xyz *= vec3(atomLight.x) + atomLight.y * vLightFront;", 3),
        (varyings, varyings + " varying vec3 lensNormal; varying vec3 lensKey;", 6),
        (direction, direction + " lensNormal = transformedNormal; lensKey = dirVector;", 3),
    ]
    for color, count in (("vColor", 2), ("color", 1)):
        blend = f"gl_FragColor = gl_FragColor * vec4( {color}, opacity );"
        meshes.append((blend, blend + " if(lensFinish > 0.5) gl_FragColor = lensMesh("
                       + color + ", lensNormal, lensKey, opacity);", count))
    for old, new, count in meshes:
        if source.count(old) != count:
            raise ValueError("Pinned renderer changed; review Lambert lighting before updating")
        source = source.replace(old, new)
    return source


def periodic_renderer(source: str) -> str:
    """Expose instanced mesh draws in the pinned renderer, including the AO depth pass.

    Transform positions in model space. This covers both stick endpoints,
    impostor depth, triangle meshes and lines. Sprite labels and the final
    full-screen blit have their own draw paths and stay single-instance.
    """
    import json

    # WebGL2 supplies zero for gl_InstanceID in a non-instanced draw. No
    # additional buffers, attributes or program variants are needed.
    declaration = "uniform mat4 modelViewMatrix;"
    if source.count(declaration) != 12:
        raise ValueError("Pinned renderer changed. Review the model-space vertex shaders before updating.")
    vertex = declaration + """
uniform highp mat3 latticeBasis;
uniform highp ivec2 latticeXY;
mat4 cellViewMatrix() {
    mat4 view = modelViewMatrix;
    if (gl_InstanceID > 0) {
        int row = gl_InstanceID / latticeXY.x;
        vec3 cell = vec3(gl_InstanceID % latticeXY.x, row % latticeXY.y, row / latticeXY.y);
        view[3].xyz += mat3(view) * (latticeBasis * cell);
    }
    return view;
}
#define modelViewMatrix cellViewMatrix()
"""
    shader = 'v=this.getShader("vertex",p+t)'
    patched = ('v=this.getShader("vertex",p+(this.isWebGL1()?t:t.replace('
               + json.dumps(declaration) + ',' + json.dumps(vertex) + ')))')
    replacements = [(shader, patched)]
    # In renderBuffer, a is the active GL program and s is the scene object.
    for draw, arguments in (
        ("this._gl.drawElements(this._gl.TRIANGLES,l,this._gl.UNSIGNED_SHORT,0)", "this._gl.TRIANGLES,l"),
        ("this._gl.drawElements(this._gl.LINES,h,this._gl.UNSIGNED_SHORT,0)", "this._gl.LINES,h"),
        ("this._gl.drawArrays(this._gl.LINES,0,h)", "this._gl.LINES,h,false"),
        ("this._extInstanced.drawElementsInstancedANGLE(this._gl.TRIANGLES,l,this._gl.UNSIGNED_SHORT,0,n.radiusArray.length)",
         "this._gl.TRIANGLES,l,true,n.radiusArray.length"),
    ):
        replacements.append((draw, f"(this.cellImages?this.cellImages.draw(this,a,s,{arguments}):{draw})"))
    for old, new in replacements:
        if source.count(old) != 1:
            raise ValueError("Pinned renderer changed; review periodic draw adapter before updating")
        source = source.replace(old, new)
    return source

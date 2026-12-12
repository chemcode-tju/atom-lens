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

    Supply one vec4 per renderer through 3Dmol's own uniform loader. The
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
    shading = (
        "vec3 key = normalize(vLight); "
        "float diffuse = max(dot(norm, key), 0.0); "
        "vec3 halfway = normalize(key + vec3(0.0, 0.0, 1.0)); "
        "float shine = pow(max(dot(norm, halfway), 0.0), atomLight.w); "
        "color = color * (atomLight.x + atomLight.y * diffuse) + vec3(atomLight.z * shine);"
    )
    replacements = [
        (init, init + '("sphereimposter"===s||"stickimposter"===s||s.startsWith("lambert")||s==="instanced")&&('
         'e.fragmentShader="uniform vec4 atomLight; "+e.fragmentShader,'
         'e.uniforms.atomLight={type:"f4",value:[]}),'),
        (upload, 'h.atomLight&&(h.atomLight.value=this.atomLight),' + upload),
        # Shaded clones of line materials drop the unit cell in the AO pass.
        ("(this._AOEnabled||e.hasAO)&&(e.opaqueShaded=",
         "((this._AOEnabled&&r.imposter)||e.hasAO)&&(e.opaqueShaded="),
        # The cartoon mesh uses Lambert shading on both sides of the ribbon.
        ("gl_FragColor.xyz *= vLightBack;", "gl_FragColor.xyz *= vec3(atomLight.x) + atomLight.y * vLightBack;"),
        (sphere, "vec3 color = vColor; " + shading),
        (stick, shading),
    ]
    for old, new in replacements:
        if source.count(old) != 1:
            raise ValueError("Pinned renderer changed; review lighting adapter before updating")
        source = source.replace(old, new)
    front = "gl_FragColor.xyz *= vLightFront;"
    if source.count(front) != 3:
        raise ValueError("Pinned renderer changed; review Lambert lighting before updating")
    return source.replace(front, "gl_FragColor.xyz *= vec3(atomLight.x) + atomLight.y * vLightFront;")

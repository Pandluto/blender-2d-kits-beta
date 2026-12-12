# SPDX-License-Identifier: GPL-3.0-or-later
"""blender2dkits.translate_data - lookup table: After Effects / Fusion / DaVinci Resolve effect -> Blender-native recipe or toolkit call.

Pure data, no ``bpy`` import: it loads in plain Python. One dict per source effect or feature in ``ENTRIES``:

    source        'ae' | 'fusion' | 'resolve'
    category      the source's own menu category ('Blur & Sharpen', 'Layer', 'Shape operators', 'Nodes', 'OpenFX', ...)
    name          the English UI name; aliases = other spellings and the Chinese UI name
    route         'native' = a Blender node / F-curve modifier / constraint / Geometry Nodes graph does the work (the agent
                  wires it, usually inside an ``fx.register(id, 'comp', builder)`` wrapper or on the object itself);
                  'kit' = a toolkit call already does it (it is built on native nodes underneath);
                  'custom' = neither gets close enough; write an algorithm (bake stage via ``fx.register(..., 'bake')``,
                  ``bake.bake_layer``, ``glsl.glsl_layer``, a GN graph, or a plugin). ``custom_hint`` says how.
    blender       the native recipe in words (node names, sockets, units). Priority-1 entries give the full wiring.
    bl_idnames    every native type the recipe uses: node ``bl_idname``s, ``FModifier:<TYPE>``, ``Constraint:<TYPE>``,
                  ``Modifier:<TYPE>``. All of them are in ``VERIFIED`` (listed from Blender 5.3.0 headless, 2026-12-03).
    kit           the toolkit call(s), or None. Names in ``PENDING_APIS`` are being added in parallel (not final).
    params        {source parameter: how to set it}.
    recipe        ordered setup and timing steps for a compound technique, otherwise an empty list.
    fidelity      honest guess of visual similarity at 1:1 ('~99%'); fidelity_basis says how it was obtained.
    fidelity_basis 'estimate' (nobody rendered both and compared) | 'measured'. Every row here is 'estimate' for the
                  source-vs-Blender comparison; DBLUR_PROBE below is a measurement of the Blender side only.
    priority      1 = the ~40 effects motion graphics uses most (complete mapping), 2 = common, 3 = rare (one line).
    pending       True when the row relies on a name in PENDING_APIS.
    notes         limits and what differs.
    custom_hint   for route 'custom' (and for native rows that need a small wrapper): how to build it.

``markdown()`` renders the per-category tables of ``docs/translate.md``. ``find(name, source=None)`` is a plain lookup.
"""

SOURCES = ('ae', 'fusion', 'resolve')
ROUTES = ('native', 'kit', 'custom')
BASES = ('estimate', 'measured')
REQUIRED = ('source', 'category', 'name', 'aliases', 'route', 'blender', 'bl_idnames', 'kit', 'params', 'fidelity',
            'fidelity_basis', 'priority', 'pending', 'notes', 'custom_hint', 'recipe')

# Toolkit names that are being added in parallel (wave 4): APIs not final, rows using them carry pending=True.
PENDING_APIS = ()   # names being built in parallel; the wave-4 APIs (anim / comp / text / particles / fx / shape) shipped 2026-12-03

# Measured 2026-12-03 in Blender 5.3.0 (probe through an fx.register comp effect, 240 x 240 frame, 4 px dots):
# what CompositorNodeDBlur does. Blender side only; nothing here was compared against After Effects.
DBLUR_PROBE = {
    'defaults': {'Samples': 1, 'Center': (0.5, 0.5), 'Rotation': 0.0, 'Scale': 1.0, 'Amount': 0.0, 'Direction': 0.0},
    'Amount': 'fraction of the frame DIAGONAL (0.1 on 240 x 240 -> a 34 px streak); one-sided box (mean of the samples)',
    'Direction': 'radians; the streak extends along -(cos a, sin a) in screen px (y down): 0 -> to the left, pi/2 -> upward',
    'Rotation': 'radians, total spin angle, one-sided (0.2 rad at 60 px from Center -> a 12 px arc)',
    'Scale': 'end zoom factor about Center, one-sided (1.2: a point 60 px out smears to 72 px; 0.8: inward to 48 px)',
    'Center': 'normalised 0..1, default frame centre',
    'Samples': 'default 1 = no blur at all; use 32..64 (enough samples = smooth streak)',
    'correction (motionfx, 2026-12-03)': 'Samples is an EXPONENT: the node averages 2^Samples + 1 copies (one unmoved), '
                                         'capped at ceil(diagonal) steps; Samples 1 does blur (3 copies) once Amount > 0. '
                                         'Positive Rotation smears counter-clockwise on screen. fx.directional_blur / '
                                         'fx.radial_blur (motionfx) wrap it two-sided.',
}

# Menu values (NodeSocketMenu) accepted by Blender 5.3.0, tried one by one.
VERIFIED_MENUS = {
    'CompositorNodeGlare.Type': ['Bloom', 'Ghosts', 'Streaks', 'Fog Glow', 'Simple Star', 'Sun Beams', 'Kernel'],
    'CompositorNodeBlur.Type': ['Flat', 'Tent', 'Quadratic', 'Cubic', 'Gaussian', 'Fast Gaussian'],
    'CompositorNodeLensdist.Type': ['Radial', 'Horizontal'],
    'CompositorNodeKuwahara.Type': ['Classic', 'Anisotropic'],
    'CompositorNodeDilateErode.Type': ['Steps', 'Threshold', 'Distance', 'Feather'],
    'CompositorNodeFilter.Type': ['Soften', 'Box Sharpen', 'Diamond Sharpen', 'Laplace', 'Sobel', 'Prewitt', 'Kirsch', 'Shadow'],
    'CompositorNodeColorBalance.Type': ['Lift/Gamma/Gain', 'Offset/Power/Slope (ASC-CDL)', 'White Point'],
    'CompositorNodeSetAlpha.Type': ['Apply Mask', 'Replace Alpha'],
    'CompositorNodeScale.Type': ['Relative', 'Absolute', 'Scene Size', 'Render Size'],
    'CompositorNodeTransform.Interpolation': ['Nearest', 'Bilinear', 'Bicubic', 'Anisotropic'],
    'CompositorNodeTransform.Extension X': ['Clip', 'Extend', 'Repeat'],   # no 'Mirror' in 5.3
    'ShaderNodeTexNoise.noise_type': ['MULTIFRACTAL', 'RIDGED_MULTIFRACTAL', 'HYBRID_MULTIFRACTAL', 'FBM', 'HETERO_TERRAIN'],
    'ShaderNodeTexVoronoi.feature': ['F1', 'F2', 'SMOOTH_F1', 'DISTANCE_TO_EDGE', 'N_SPHERE_RADIUS'],
    'ShaderNodeTexWave.wave_profile': ['SIN', 'SAW', 'TRI'],
    'FModifierNoise.blend_type': ['REPLACE', 'ADD', 'SUBTRACT', 'MULTIPLY'],
    'FModifierCycles.mode_after': ['NONE', 'REPEAT', 'REPEAT_OFFSET', 'MIRROR'],
    'FModifierFunctionGenerator.function_type': ['SIN', 'COS', 'TAN', 'SQRT', 'LN', 'SINC'],
}

# Node types that Blender 5.3.0 lets you create (nodes.new succeeded), per tree, and the enum identifiers of F-curve
# modifiers, constraints and object modifiers. Listed headless on 2026-12-03 (script: tests/translate_data/list_native.py).
# Docs that name a native type must use one of these.
_VERIFIED_RAW = {
    'compositor': '''
        CompositorNodeAlphaOver CompositorNodeAntiAliasing CompositorNodeBilateralblur CompositorNodeBlankImage
        CompositorNodeBlur CompositorNodeBokehBlur CompositorNodeBokehImage CompositorNodeBoxMask
        CompositorNodeBrightContrast CompositorNodeChannelMatte CompositorNodeChromaMatte CompositorNodeColorBalance
        CompositorNodeColorCorrection CompositorNodeColorMatte CompositorNodeColorSpill CompositorNodeCombineColor
        CompositorNodeConvertColorSpace CompositorNodeConvertToDisplay CompositorNodeConvolve CompositorNodeCornerPin
        CompositorNodeCrop CompositorNodeCryptomatte CompositorNodeCryptomatteV2 CompositorNodeCurveRGB
        CompositorNodeDBlur CompositorNodeDefocus CompositorNodeDenoise CompositorNodeDespeckle CompositorNodeDiffMatte
        CompositorNodeDilateErode CompositorNodeDisplace CompositorNodeDistanceMatte CompositorNodeDoubleEdgeMask
        CompositorNodeEllipseMask CompositorNodeExposure CompositorNodeFilter CompositorNodeFlip CompositorNodeGlare
        CompositorNodeGroup CompositorNodeHueCorrect CompositorNodeHueSat CompositorNodeIDMask CompositorNodeImage
        CompositorNodeImageCoordinates CompositorNodeImageInfo CompositorNodeInpaint CompositorNodeInvert
        CompositorNodeKeying CompositorNodeKeyingScreen CompositorNodeKuwahara CompositorNodeLensdist
        CompositorNodeLevels CompositorNodeLumaMatte CompositorNodeMapUV CompositorNodeMask CompositorNodeMaskToSDF
        CompositorNodeMovieClip CompositorNodeMovieDistortion CompositorNodeNormal CompositorNodeNormalize
        CompositorNodeOutputFile CompositorNodePixelate CompositorNodePlaneTrackDeform CompositorNodePosterize
        CompositorNodePremulKey CompositorNodeRGB CompositorNodeRGBToBW CompositorNodeRLayers
        CompositorNodeRelativeToPixel CompositorNodeRotate CompositorNodeScale CompositorNodeSceneTime
        CompositorNodeSeparateColor CompositorNodeSequencerStripInfo CompositorNodeSetAlpha CompositorNodeSplit
        CompositorNodeStabilize CompositorNodeStringToImage CompositorNodeSwitch CompositorNodeSwitchView
        CompositorNodeTime CompositorNodeTonemap CompositorNodeTrackPos CompositorNodeTransform CompositorNodeTranslate
        CompositorNodeVecBlur CompositorNodeViewer CompositorNodeZcombine FunctionNodeAlignRotationToVector
        FunctionNodeAxesToRotation FunctionNodeAxisAngleToRotation FunctionNodeBitMath FunctionNodeBooleanMath
        FunctionNodeCombineMatrix FunctionNodeCombineTransform FunctionNodeCompare FunctionNodeEulerToRotation
        FunctionNodeFindInString FunctionNodeFloatToInt FunctionNodeFormatString FunctionNodeGetVectorComponent
        FunctionNodeHashValue FunctionNodeInputBool FunctionNodeInputInt FunctionNodeInputIntVector
        FunctionNodeInputMenu FunctionNodeInputRotation FunctionNodeInputSpecialCharacters FunctionNodeInputString
        FunctionNodeInputVector FunctionNodeIntegerMath FunctionNodeInvertMatrix FunctionNodeInvertRotation
        FunctionNodeMatchString FunctionNodeMatrixDeterminant FunctionNodeMatrixMultiply FunctionNodeMatrixSVD
        FunctionNodeProjectPoint FunctionNodeQuaternionToRotation FunctionNodeRandomValue FunctionNodeReplaceString
        FunctionNodeReverseString FunctionNodeRotateRotation FunctionNodeRotateVector FunctionNodeRotationToAxisAngle
        FunctionNodeRotationToEuler FunctionNodeRotationToQuaternion FunctionNodeSeparateMatrix
        FunctionNodeSeparateTransform FunctionNodeSetStringCase FunctionNodeSliceString FunctionNodeStringLength
        FunctionNodeStringToValue FunctionNodeTransformDirection FunctionNodeTransformPoint FunctionNodeTransposeMatrix
        FunctionNodeTrimString FunctionNodeValueToString ShaderNodeBlackbody ShaderNodeClamp ShaderNodeCombineXYZ
        ShaderNodeFloatCurve ShaderNodeGamma ShaderNodeMapRange ShaderNodeMath ShaderNodeMix ShaderNodeMixRGB
        ShaderNodeRGBCurve ShaderNodeRadialTiling ShaderNodeSeparateXYZ ShaderNodeTexBrick ShaderNodeTexChecker
        ShaderNodeTexGabor ShaderNodeTexGradient ShaderNodeTexMagic ShaderNodeTexNoise ShaderNodeTexVoronoi
        ShaderNodeTexWave ShaderNodeTexWhiteNoise ShaderNodeValToRGB ShaderNodeValue ShaderNodeVectorCurve
        ShaderNodeVectorMath ShaderNodeVectorRotate
    ''',
    'shader': '''
        ShaderNodeAddShader ShaderNodeAmbientOcclusion ShaderNodeAttribute ShaderNodeBackground ShaderNodeBevel
        ShaderNodeBlackbody ShaderNodeBrightContrast ShaderNodeBsdfAnisotropic ShaderNodeBsdfDiffuse ShaderNodeBsdfGlass
        ShaderNodeBsdfHair ShaderNodeBsdfHairPrincipled ShaderNodeBsdfMetallic ShaderNodeBsdfPrincipled
        ShaderNodeBsdfRayPortal ShaderNodeBsdfRefraction ShaderNodeBsdfSheen ShaderNodeBsdfToon
        ShaderNodeBsdfTranslucent ShaderNodeBsdfTransparent ShaderNodeBump ShaderNodeCameraData ShaderNodeClamp
        ShaderNodeCombineColor ShaderNodeCombineXYZ ShaderNodeDisplacement ShaderNodeEeveeSpecular ShaderNodeEmission
        ShaderNodeFloatCurve ShaderNodeFresnel ShaderNodeGamma ShaderNodeGroup ShaderNodeHairInfo ShaderNodeHoldout
        ShaderNodeHueSaturation ShaderNodeInvert ShaderNodeLayerWeight ShaderNodeLightAccumulation
        ShaderNodeLightEvaluation ShaderNodeLightFalloff ShaderNodeLightInfo ShaderNodeLightIterInternalInput
        ShaderNodeLightIterInternalOutput ShaderNodeLightPath ShaderNodeMapRange ShaderNodeMapping ShaderNodeMath
        ShaderNodeMix ShaderNodeMixRGB ShaderNodeMixShader ShaderNodeNewGeometry ShaderNodeNormal ShaderNodeNormalMap
        ShaderNodeObjectInfo ShaderNodeOutputAOV ShaderNodeOutputLight ShaderNodeOutputLineStyle
        ShaderNodeOutputMaterial ShaderNodeOutputWorld ShaderNodeParticleInfo ShaderNodePointInfo ShaderNodeRGB
        ShaderNodeRGBCurve ShaderNodeRGBToBW ShaderNodeRadialTiling ShaderNodeRaycast ShaderNodeScript
        ShaderNodeSeparateColor ShaderNodeSeparateXYZ ShaderNodeShaderToRGB ShaderNodeShadowRaycast ShaderNodeSqueeze
        ShaderNodeSubsurfaceScattering ShaderNodeTangent ShaderNodeTexBrick ShaderNodeTexChecker ShaderNodeTexCoord
        ShaderNodeTexEnvironment ShaderNodeTexGabor ShaderNodeTexGradient ShaderNodeTexIES ShaderNodeTexImage
        ShaderNodeTexMagic ShaderNodeTexNoise ShaderNodeTexSky ShaderNodeTexVoronoi ShaderNodeTexWave
        ShaderNodeTexWhiteNoise ShaderNodeUVAlongStroke ShaderNodeUVMap ShaderNodeValToRGB ShaderNodeValue
        ShaderNodeVectorCurve ShaderNodeVectorDisplacement ShaderNodeVectorMath ShaderNodeVectorRotate
        ShaderNodeVectorTransform ShaderNodeVertexColor ShaderNodeVolumeAbsorption ShaderNodeVolumeCoefficients
        ShaderNodeVolumeInfo ShaderNodeVolumePrincipled ShaderNodeVolumeScatter ShaderNodeWavelength ShaderNodeWireframe
    ''',
    'geometry': '''
        FunctionNodeAlignEulerToVector FunctionNodeAlignRotationToVector FunctionNodeAxesToRotation
        FunctionNodeAxisAngleToRotation FunctionNodeBitMath FunctionNodeBooleanMath FunctionNodeCombineColor
        FunctionNodeCombineMatrix FunctionNodeCombineTransform FunctionNodeCompare FunctionNodeEulerToRotation
        FunctionNodeFindInString FunctionNodeFloatToInt FunctionNodeFormatString FunctionNodeGetVectorComponent
        FunctionNodeHashValue FunctionNodeInputBool FunctionNodeInputColor FunctionNodeInputInt
        FunctionNodeInputIntVector FunctionNodeInputMenu FunctionNodeInputRotation FunctionNodeInputSpecialCharacters
        FunctionNodeInputString FunctionNodeInputVector FunctionNodeIntegerMath FunctionNodeInvertMatrix
        FunctionNodeInvertRotation FunctionNodeMatchString FunctionNodeMatrixDeterminant FunctionNodeMatrixMultiply
        FunctionNodeMatrixSVD FunctionNodeProjectPoint FunctionNodeQuaternionToRotation FunctionNodeRandomValue
        FunctionNodeReplaceString FunctionNodeReverseString FunctionNodeRotateEuler FunctionNodeRotateRotation
        FunctionNodeRotateVector FunctionNodeRotationToAxisAngle FunctionNodeRotationToEuler
        FunctionNodeRotationToQuaternion FunctionNodeSeparateColor FunctionNodeSeparateMatrix
        FunctionNodeSeparateTransform FunctionNodeSetStringCase FunctionNodeSliceString FunctionNodeSplitString
        FunctionNodeStringLength FunctionNodeStringToValue FunctionNodeTransformDirection FunctionNodeTransformPoint
        FunctionNodeTransposeMatrix FunctionNodeTrimString FunctionNodeValueToString GeometryNodeAccumulateField
        GeometryNodeAttributeDomainSize GeometryNodeAttributeStatistic GeometryNodeBake GeometryNodeBlurAttribute
        GeometryNodeBoneInfo GeometryNodeBoundBox GeometryNodeCameraInfo GeometryNodeCaptureAttribute
        GeometryNodeClosureToList GeometryNodeClusterByConnected GeometryNodeClusterByDistance
        GeometryNodeCollectionChildren GeometryNodeCollectionInfo GeometryNodeCombineList GeometryNodeConstructCurves
        GeometryNodeConvexHull GeometryNodeCornersOfEdge GeometryNodeCornersOfFace GeometryNodeCornersOfVertex
        GeometryNodeCubeGridTopology GeometryNodeCurveArc GeometryNodeCurveEndpointSelection
        GeometryNodeCurveHandleTypeSelection GeometryNodeCurveLength GeometryNodeCurveOfPoint
        GeometryNodeCurvePrimitiveBezierSegment GeometryNodeCurvePrimitiveCircle GeometryNodeCurvePrimitiveLine
        GeometryNodeCurvePrimitiveQuadrilateral GeometryNodeCurveQuadraticBezier GeometryNodeCurveSetHandles
        GeometryNodeCurveSpiral GeometryNodeCurveSplineType GeometryNodeCurveStar GeometryNodeCurveToMesh
        GeometryNodeCurveToPoints GeometryNodeCurvesToGreasePencil GeometryNodeDeformCurvesOnSurface
        GeometryNodeDeleteGeometry GeometryNodeDistributePointsInGrid GeometryNodeDistributePointsInVolume
        GeometryNodeDistributePointsOnFaces GeometryNodeDualMesh GeometryNodeDuplicateElements
        GeometryNodeEdgePathsToCurves GeometryNodeEdgePathsToSelection GeometryNodeEdgesOfCorner
        GeometryNodeEdgesOfVertex GeometryNodeEdgesToFaceGroups GeometryNodeExtrudeMesh GeometryNodeFaceOfCorner
        GeometryNodeFieldAtIndex GeometryNodeFieldAverage GeometryNodeFieldMinAndMax GeometryNodeFieldOnDomain
        GeometryNodeFieldToGrid GeometryNodeFieldToList GeometryNodeFieldVariance GeometryNodeFillCurve
        GeometryNodeFilletCurve GeometryNodeFilterList GeometryNodeFlipFaces GeometryNodeForeachGeometryElementInput
        GeometryNodeForeachGeometryElementOutput GeometryNodeGeometryMaterials GeometryNodeGeometryToInstance
        GeometryNodeGetAttributeNames GeometryNodeGetGeometryBundle GeometryNodeGetGeometryComponent
        GeometryNodeGetGridNames GeometryNodeGetNamedGrid GeometryNodeGizmoDial GeometryNodeGizmoLinear
        GeometryNodeGizmoTransform GeometryNodeGreasePencilColor GeometryNodeGreasePencilDrawTime
        GeometryNodeGreasePencilFillID GeometryNodeGreasePencilOpacity GeometryNodeGreasePencilStrokeSoftness
        GeometryNodeGreasePencilStrokeVisibility GeometryNodeGreasePencilToCurves GeometryNodeGridAdvect
        GeometryNodeGridClip GeometryNodeGridCurl GeometryNodeGridDeactivateVoxels GeometryNodeGridDilateAndErode
        GeometryNodeGridDivergence GeometryNodeGridGradient GeometryNodeGridInfo GeometryNodeGridLaplacian
        GeometryNodeGridMean GeometryNodeGridMedian GeometryNodeGridPrune GeometryNodeGridSolvePoisson
        GeometryNodeGridToMesh GeometryNodeGridToPoints GeometryNodeGridTopologyBoolean GeometryNodeGridVoxelize
        GeometryNodeGroup GeometryNodeImageInfo GeometryNodeImageTexture GeometryNodeImportCSV GeometryNodeImportOBJ
        GeometryNodeImportPLY GeometryNodeImportSPZ GeometryNodeImportSTL GeometryNodeImportText GeometryNodeImportVDB
        GeometryNodeIndexOfNearest GeometryNodeIndexSwitch GeometryNodeInputActiveCamera GeometryNodeInputCollection
        GeometryNodeInputCurveHandlePositions GeometryNodeInputCurveTilt GeometryNodeInputEdgeSmooth
        GeometryNodeInputFont GeometryNodeInputID GeometryNodeInputImage GeometryNodeInputIndex
        GeometryNodeInputInstanceBounds GeometryNodeInputInstanceReference GeometryNodeInputInstanceRotation
        GeometryNodeInputInstanceScale GeometryNodeInputMaterial GeometryNodeInputMaterialIndex
        GeometryNodeInputMeshEdgeAngle GeometryNodeInputMeshEdgeNeighbors GeometryNodeInputMeshEdgeVertices
        GeometryNodeInputMeshFaceArea GeometryNodeInputMeshFaceIsPlanar GeometryNodeInputMeshFaceNeighbors
        GeometryNodeInputMeshIsland GeometryNodeInputMeshVertexNeighbors GeometryNodeInputNamedAttribute
        GeometryNodeInputNamedLayerSelection GeometryNodeInputNormal GeometryNodeInputObject GeometryNodeInputPosition
        GeometryNodeInputRadius GeometryNodeInputSceneTime GeometryNodeInputShadeSmooth
        GeometryNodeInputShortestEdgePaths GeometryNodeInputSplineCyclic GeometryNodeInputSplineResolution
        GeometryNodeInputTangent GeometryNodeInputVoxelIndex GeometryNodeInstanceOnPoints GeometryNodeInstanceTransform
        GeometryNodeInstancesToPoints GeometryNodeInterpolateCurves GeometryNodeIsViewport GeometryNodeJoinGeometry
        GeometryNodeListGetItem GeometryNodeListLength GeometryNodeMaterialSelection GeometryNodeMenuSwitch
        GeometryNodeMergeByDistance GeometryNodeMergeLayers GeometryNodeMergePoints GeometryNodeMeshBevel
        GeometryNodeMeshBoolean GeometryNodeMeshCircle GeometryNodeMeshCone GeometryNodeMeshCube
        GeometryNodeMeshCylinder GeometryNodeMeshFaceSetBoundaries GeometryNodeMeshGrid GeometryNodeMeshIcoSphere
        GeometryNodeMeshLine GeometryNodeMeshToCurve GeometryNodeMeshToDensityGrid GeometryNodeMeshToPoints
        GeometryNodeMeshToSDFGrid GeometryNodeMeshToVolume GeometryNodeMeshUVSphere GeometryNodeNURBSOrder
        GeometryNodeNURBSWeight GeometryNodeObjectInfo GeometryNodeOffsetCornerInFace GeometryNodeOffsetPointInCurve
        GeometryNodePoints GeometryNodePointsOfCurve GeometryNodePointsSetType GeometryNodePointsToCurves
        GeometryNodePointsToSDFGrid GeometryNodePointsToVertices GeometryNodePointsToVolume GeometryNodeProximity
        GeometryNodeRasterizePoints GeometryNodeRaycast GeometryNodeRealizeInstances GeometryNodeRemoveAttribute
        GeometryNodeRenameAttribute GeometryNodeRepeatInput GeometryNodeRepeatOutput GeometryNodeReplaceMaterial
        GeometryNodeResampleCurve GeometryNodeReverseCurve GeometryNodeRotateInstances GeometryNodeSDFGridBoolean
        GeometryNodeSDFGridFillet GeometryNodeSDFGridLaplacian GeometryNodeSDFGridMean GeometryNodeSDFGridMeanCurvature
        GeometryNodeSDFGridMedian GeometryNodeSDFGridOffset GeometryNodeSampleCurve GeometryNodeSampleGrid
        GeometryNodeSampleGridIndex GeometryNodeSampleIndex GeometryNodeSampleNearest GeometryNodeSampleNearestSurface
        GeometryNodeSampleSoundFrequencies GeometryNodeSampleUVSurface GeometryNodeScaleElements
        GeometryNodeScaleInstances GeometryNodeSelfObject GeometryNodeSeparateComponents GeometryNodeSeparateGeometry
        GeometryNodeSetCurveHandlePositions GeometryNodeSetCurveNormal GeometryNodeSetCurveRadius
        GeometryNodeSetCurveTilt GeometryNodeSetGeometryBundle GeometryNodeSetGeometryName
        GeometryNodeSetGreasePencilColor GeometryNodeSetGreasePencilDepth GeometryNodeSetGreasePencilSoftness
        GeometryNodeSetGridBackground GeometryNodeSetGridTransform GeometryNodeSetID GeometryNodeSetInstanceTransform
        GeometryNodeSetMaterial GeometryNodeSetMaterialIndex GeometryNodeSetMeshNormal GeometryNodeSetNURBSOrder
        GeometryNodeSetNURBSWeight GeometryNodeSetPointRadius GeometryNodeSetPosition GeometryNodeSetShadeSmooth
        GeometryNodeSetSplineCyclic GeometryNodeSetSplineResolution GeometryNodeSimulationInput
        GeometryNodeSimulationOutput GeometryNodeSortElements GeometryNodeSortList GeometryNodeSplineLength
        GeometryNodeSplineParameter GeometryNodeSplitEdges GeometryNodeSplitToInstances GeometryNodeStoreNamedAttribute
        GeometryNodeStoreNamedGrid GeometryNodeStringJoin GeometryNodeStringToCurves GeometryNodeSubdivideCurve
        GeometryNodeSubdivideMesh GeometryNodeSubdivisionSurface GeometryNodeSwitch GeometryNodeTagFilter
        GeometryNodeTool3DCursor GeometryNodeToolActiveElement GeometryNodeToolFaceSet GeometryNodeToolMousePosition
        GeometryNodeToolSelection GeometryNodeToolSetFaceSet GeometryNodeToolSetSelection GeometryNodeTransferAttributes
        GeometryNodeTransform GeometryNodeTranslateInstances GeometryNodeTriangulate GeometryNodeTrimCurve
        GeometryNodeUVPackIslands GeometryNodeUVTangent GeometryNodeUVUnwrap GeometryNodeVertexOfCorner
        GeometryNodeViewer GeometryNodeViewportTransform GeometryNodeVolumeCube GeometryNodeVolumeToMesh
        GeometryNodeWarning GeometryNodeXPBDSolver ShaderNodeBlackbody ShaderNodeClamp ShaderNodeCombineXYZ
        ShaderNodeFloatCurve ShaderNodeGamma ShaderNodeMapRange ShaderNodeMath ShaderNodeMix ShaderNodeMixRGB
        ShaderNodeRGBCurve ShaderNodeRadialTiling ShaderNodeSeparateXYZ ShaderNodeTexBrick ShaderNodeTexChecker
        ShaderNodeTexGabor ShaderNodeTexGradient ShaderNodeTexMagic ShaderNodeTexNoise ShaderNodeTexVoronoi
        ShaderNodeTexWave ShaderNodeTexWhiteNoise ShaderNodeValToRGB ShaderNodeValue ShaderNodeVectorCurve
        ShaderNodeVectorMath ShaderNodeVectorRotate
    ''',
    'fmodifier': '''
        FModifier:GENERATOR FModifier:FNGENERATOR FModifier:ENVELOPE FModifier:CYCLES FModifier:NOISE FModifier:LIMITS
        FModifier:STEPPED FModifier:SMOOTH
    ''',
    'constraint': '''
        Constraint:CAMERA_SOLVER Constraint:FOLLOW_TRACK Constraint:OBJECT_SOLVER Constraint:COPY_LOCATION
        Constraint:COPY_ROTATION Constraint:COPY_SCALE Constraint:COPY_TRANSFORMS Constraint:LIMIT_DISTANCE
        Constraint:LIMIT_LOCATION Constraint:LIMIT_ROTATION Constraint:LIMIT_SCALE Constraint:MAINTAIN_VOLUME
        Constraint:TRANSFORM Constraint:TRANSFORM_CACHE Constraint:CLAMP_TO Constraint:DAMPED_TRACK Constraint:IK
        Constraint:LOCKED_TRACK Constraint:SPLINE_IK Constraint:STRETCH_TO Constraint:TRACK_TO Constraint:ACTION
        Constraint:ARMATURE Constraint:CHILD_OF Constraint:FLOOR Constraint:FOLLOW_PATH Constraint:GEOMETRY_ATTRIBUTE
        Constraint:PIVOT Constraint:SHRINKWRAP
    ''',
    'modifier': '''
        Modifier:GREASE_PENCIL_VERTEX_WEIGHT_PROXIMITY Modifier:DATA_TRANSFER Modifier:MESH_CACHE
        Modifier:MESH_SEQUENCE_CACHE Modifier:NORMAL_EDIT Modifier:WEIGHTED_NORMAL Modifier:UV_PROJECT Modifier:UV_WARP
        Modifier:VERTEX_WEIGHT_EDIT Modifier:VERTEX_WEIGHT_MIX Modifier:VERTEX_WEIGHT_PROXIMITY
        Modifier:GREASE_PENCIL_COLOR Modifier:GREASE_PENCIL_TINT Modifier:GREASE_PENCIL_OPACITY
        Modifier:GREASE_PENCIL_VERTEX_WEIGHT_ANGLE Modifier:GREASE_PENCIL_TIME Modifier:GREASE_PENCIL_TEXTURE
        Modifier:ARRAY Modifier:BEVEL Modifier:BOOLEAN Modifier:BUILD Modifier:DECIMATE Modifier:EDGE_SPLIT
        Modifier:NODES Modifier:MASK Modifier:MIRROR Modifier:MESH_TO_VOLUME Modifier:MULTIRES Modifier:REMESH
        Modifier:SCREW Modifier:SKIN Modifier:SOLIDIFY Modifier:SUBSURF Modifier:TRIANGULATE Modifier:VOLUME_TO_MESH
        Modifier:WELD Modifier:WIREFRAME Modifier:GREASE_PENCIL_ARRAY Modifier:GREASE_PENCIL_BUILD
        Modifier:GREASE_PENCIL_LENGTH Modifier:LINEART Modifier:GREASE_PENCIL_MIRROR Modifier:GREASE_PENCIL_MULTIPLY
        Modifier:GREASE_PENCIL_SIMPLIFY Modifier:GREASE_PENCIL_SUBDIV Modifier:GREASE_PENCIL_ENVELOPE
        Modifier:GREASE_PENCIL_OUTLINE Modifier:ARMATURE Modifier:CAST Modifier:CURVE Modifier:DISPLACE Modifier:HOOK
        Modifier:LAPLACIANDEFORM Modifier:LATTICE Modifier:MESH_DEFORM Modifier:SHRINKWRAP Modifier:SIMPLE_DEFORM
        Modifier:SMOOTH Modifier:CORRECTIVE_SMOOTH Modifier:LAPLACIANSMOOTH Modifier:SURFACE_DEFORM Modifier:WARP
        Modifier:WAVE Modifier:VOLUME_DISPLACE Modifier:GREASE_PENCIL_HOOK Modifier:GREASE_PENCIL_NOISE
        Modifier:GREASE_PENCIL_OFFSET Modifier:GREASE_PENCIL_SMOOTH Modifier:GREASE_PENCIL_THICKNESS
        Modifier:GREASE_PENCIL_LATTICE Modifier:GREASE_PENCIL_DASH Modifier:GREASE_PENCIL_ARMATURE
        Modifier:GREASE_PENCIL_SHRINKWRAP Modifier:CLOTH Modifier:COLLISION Modifier:DYNAMIC_PAINT Modifier:EXPLODE
        Modifier:FLUID Modifier:OCEAN Modifier:PARTICLE_INSTANCE Modifier:PARTICLE_SYSTEM Modifier:SOFT_BODY
        Modifier:SURFACE
    ''',
}


def _split(s):
    return tuple(s.split())


VERIFIED = {k: frozenset(_split(v)) for k, v in _VERIFIED_RAW.items()}
VERIFIED_ALL = frozenset().union(*VERIFIED.values())


def _e(source, category, name, route, blender, kit=None, *, aliases=(), nodes=(), params=None, fidelity='~95%',
       priority=2, pending=False, notes='', custom_hint=None, basis='estimate', recipe=()):
    return dict(source=source, category=category, name=name, aliases=list(aliases), route=route, blender=blender,
                bl_idnames=list(nodes), kit=kit, params=dict(params or {}), fidelity=fidelity, fidelity_basis=basis,
                priority=priority, pending=pending, notes=notes, custom_hint=custom_hint, recipe=list(recipe))


# Shared recipes (several sources use the same Blender wiring) -------------------------------------------------------
_GLOW_RECIPE = (
    "fx.register('<id>_glow', 'comp', builder): split premultiplied img -> CompositorNodePremulKey (To Straight) -> "
    "luma L = .2126R+.7152G+.0722B (ShaderNodeMath MULTIPLY_ADD x3) -> mask m = clamp((L - threshold) / softness + 0.5) "
    "(ShaderNodeMath, Clamp on) -> multiply all four premultiplied channels by m (CompositorNodeSeparateColor -> "
    "ShaderNodeMath MULTIPLY -> CompositorNodeCombineColor) -> blur.gaussian(tree, socket, sigma) (calibrated CompositorNodeBlur) -> "
    "x intensity -> ShaderNodeMix (data_type RGBA, blend ADD, factor 1) onto the ORIGINAL premultiplied img; keep alpha = "
    "max(alpha, glow alpha). Glow colour 'A & B colours' = ShaderNodeValToRGB on the glow luma before the add.")
_GLOW_NODES = ('CompositorNodePremulKey', 'CompositorNodeSeparateColor', 'CompositorNodeCombineColor', 'ShaderNodeMath',
               'ShaderNodeMix', 'CompositorNodeBlur', 'ShaderNodeValToRGB', 'CompositorNodeAlphaOver')
_DBLUR_LINEAR = (
    "CompositorNodeDBlur in an fx.register comp builder: Samples 48, Amount = L_total / diag (diag = sqrt(W^2 + H^2) of "
    "the frame), Direction = a (radians, screen convention of DBLUR_PROBE: the streak grows along -(cos a, sin a)). The node "
    "is ONE-sided; for a symmetric blur of total length L follow it with CompositorNodeTranslate X = +L/2 cos a, "
    "Y = +L/2 sin a (Translate +Y is UP, screen y is down, so this is +L/2 sin a in Blender = the streak re-centred).")
_NOISE_COMP = (
    "Noise texture inside the compositor (5.3 allows texture nodes there): CompositorNodeImageCoordinates(img).Pixel -> "
    "ShaderNodeVectorMath (SCALE 1/size_px, ADD offset) -> ShaderNodeTexNoise (noise_dimensions '4D', W = evolution, "
    "noise_type 'FBM', Detail = complexity - 1, Roughness = sub influence, Lacunarity = 1 / sub scaling) -> "
    "ShaderNodeMapRange (contrast / brightness).")
_NOISE_NODES = ('CompositorNodeImageCoordinates', 'ShaderNodeVectorMath', 'ShaderNodeTexNoise', 'ShaderNodeMapRange')
_GRAIN_RECIPE = (
    "Per-frame grain: core.shader_layer (or a comp builder) -> pixel coords / grain size (ShaderNodeVectorMath SCALE) -> "
    "ShaderNodeTexWhiteNoise (noise_dimensions '4D', W = frame via a driver or keyed value, per-frame CONSTANT keys) -> "
    "centre: value - 0.5 -> blur.gaussian(sigma = softness) for soft grain -> blend 'overlay' (or 'soft-light') at "
    "opacity = intensity over the picture. Colour grain: 3 noises (W, W+1, W+2) into R, G, B.")
_GRAIN_NODES = ('ShaderNodeVectorMath', 'ShaderNodeTexWhiteNoise', 'ShaderNodeMath', 'CompositorNodeBlur')
_MAPUV = ("CompositorNodeMapUV with a UV built from CompositorNodeImageCoordinates(img).Normalized and ShaderNodeVectorMath "
          "/ ShaderNodeMath (the warp formula); Interpolation 'Bilinear' (or 'Anisotropic'), Extension 'Clip'.")
_MAPUV_NODES = ('CompositorNodeMapUV', 'CompositorNodeImageCoordinates', 'ShaderNodeVectorMath', 'ShaderNodeMath')
_WIPE_COMP = ("fx.register('<id>', 'comp', builder): CompositorNodeImageCoordinates(img).Pixel (integer px, y up, origin "
              "bottom-left: use x + 0.5, H - y - 0.5 for screen pixel centres) -> ShaderNodeMath graph -> coverage c in 0..1 -> "
              "multiply all four premultiplied channels (CompositorNodeSeparateColor / CombineColor or ShaderNodeMix "
              "MULTIPLY on RGB + Math on A). Completion is a keyable Param.")
_WIPE_NODES = ('CompositorNodeImageCoordinates', 'ShaderNodeMath', 'CompositorNodeSeparateColor', 'CompositorNodeCombineColor')
_MEASURE_SIGMA = ("k is NOT known: render a hard vertical edge through the source effect once, read a row, and get sigma "
                  "with blur.step_sigma(profile); k = sigma / setting. Until then start with k = 0.5 and check by eye.")

ENTRIES = []
A = ENTRIES.append

# ===================================================================================================== After Effects
# ---------------------------------------------------------------- Blur & Sharpen
A(_e('ae', 'Blur & Sharpen', 'Gaussian Blur', 'kit',
     "CompositorNodeBlur Type 'Gaussian' on the layer's premultiplied pass; the toolkit's calibrated table turns sigma into "
     "the node Size (blur.size_for_sigma).",
     'fx.blur(sigma) / fx.blur((sx, sy)); keyed: fx.of(L)[i].key("sigma_x", v, f)',
     aliases=['高斯模糊', 'Gaussian Blur (Legacy)', 'Blur'], nodes=['CompositorNodeBlur'], priority=1, fidelity='~97%',
     params={'Blurriness': 'sigma = Blurriness * k. ' + _MEASURE_SIGMA,
             'Blur Dimensions': "Horizontal and Vertical -> fx.blur(s); Horizontal -> fx.blur((s, 0)); Vertical -> fx.blur((0, s))",
             'Repeat Edge Pixels': "off = default (transparent outside the layer). On: give the layer a rect larger than the "
                                   "picture with extension='EXTEND' (core.image_layer) or blur a clamped copy; no flag"},
     notes="Kernel shape is Gaussian on both sides; only the Blurriness->sigma factor is unknown. Blur runs on "
           "premultiplied colour like AE (no dark fringes). Animated Blurriness: key sigma (calibration per frame)."))
A(_e('ae', 'Blur & Sharpen', 'Fast Box Blur', 'kit',
     "Iterations >= 3: a Gaussian (CompositorNodeBlur 'Gaussian'). Iterations 1: CompositorNodeBlur Type 'Flat' "
     "(box), Size = Blur Radius.", 'fx.blur(sigma)',
     aliases=['快速方框模糊', 'Fast Blur', '快速模糊', 'Box Blur'], nodes=['CompositorNodeBlur'], fidelity='~95%',
     params={'Blur Radius': 'box of radius r repeated n times: sigma = r * sqrt(n / 3) (variance of a box of width 2r+1 '
                            'is ((2r+1)^2 - 1) / 12 per pass)',
             'Iterations': 'n; 1 = flat box (native Flat), 3+ = Gaussian is within ~2 %',
             'Blur Dimensions': 'as Gaussian Blur'},
     notes="sigma formula is the box-variance identity, not measured against AE."))
A(_e('ae', 'Blur & Sharpen', 'Directional Blur', 'native', _DBLUR_LINEAR, 'fx.register (comp wrapper)',
     aliases=['定向模糊', 'Motion Blur (effect)', '方向模糊'], nodes=['CompositorNodeDBlur', 'CompositorNodeTranslate'],
     priority=1, fidelity='~93%',
     params={'Direction': 'AE 0 deg = vertical streak, clockwise. Blender a (radians) = radians(Direction - 90) in the '
                          'DBLUR_PROBE screen convention (a streak is symmetric, so a and a + pi are the same once centred)',
             'Blur Length': 'L px. Assumed to be the TOTAL streak length (both sides together); verify once against an AE '
                            'render of a dot. Amount = L / diag'},
     notes="AE's kernel is symmetric and smooth-edged; DBlur is a one-sided box (measured), so the end falloff differs "
           "slightly (box vs AE's soft ends). For a closer kernel: Rotate (CompositorNodeRotate -a) -> CompositorNodeBlur "
           "Gaussian on x only -> Rotate back (costs a resample).",
     custom_hint="Register once as fx.register('directional_blur', 'comp', [Param('length'), Param('angle')], builder)."))
A(_e('ae', 'Blur & Sharpen', 'Radial Blur', 'native',
     "CompositorNodeDBlur in a comp builder. Spin: Rotation = radians(Amount_deg) (one-sided spin about Center); for AE's "
     "symmetric spin rotate the result back by half: CompositorNodeRotate(-Amount/2) about the same centre is only right "
     "when Center is the frame centre, otherwise use CompositorNodeTransform. Zoom: Scale = 1 + Amount * kz (one-sided "
     "outward, see DBLUR_PROBE). Samples 64.", 'fx.register (comp wrapper)',
     aliases=['径向模糊', 'Spin Blur', 'Zoom Blur'], nodes=['CompositorNodeDBlur', 'CompositorNodeRotate', 'CompositorNodeTransform'],
     priority=1, fidelity='~90%',
     params={'Amount': 'Spin: degrees of total arc (assumed; check). Zoom: kz unknown, start Scale = 1 + Amount / 100',
             'Center': 'DBlur Center = (x / W, 1 - y / H) (normalised, y up)',
             'Type': "Spin -> Rotation; Zoom -> Scale",
             'Antialiasing (Best Quality)': 'Samples 64 (Low: 16)'},
     notes="AE zoom blur grows both ways around each point; DBlur grows one way only (measured). Use Scale = 1 + a/2 then a "
           "second DBlur with Scale = 1/(1 + a/2) and average, if the asymmetry shows."))
A(_e('ae', 'Blur & Sharpen', 'CC Radial Fast Blur', 'native',
     "CompositorNodeDBlur Scale = 1 + Amount/100 (zoom streaks), Center from the effect; 'Brightest' zoom mode = a "
     "Lighten blend of the streak over the original.", 'fx.register (comp wrapper)',
     aliases=['CC 径向快速模糊'], nodes=['CompositorNodeDBlur'], fidelity='~85%',
     params={'Amount': 'Scale = 1 + Amount / 100 (unmeasured)', 'Zoom': 'Standard -> plain; Brightest -> lighten; Darkest -> darken'},
     notes="Streak is one-sided outward, which is what CC Radial Fast Blur looks like."))
A(_e('ae', 'Blur & Sharpen', 'Camera Lens Blur', 'native',
     "CompositorNodeBokehBlur (Size px, Bokeh input from CompositorNodeBokehImage: Flaps = Iris Shape blades, Angle = "
     "Rotation, Rounding = Roundness); per-pixel size via the Mask input = Blur Map.", 'fx.register (comp wrapper)',
     aliases=['摄像机镜头模糊', 'Lens Blur'], nodes=['CompositorNodeBokehBlur', 'CompositorNodeBokehImage'], fidelity='~88%',
     params={'Blur Radius': 'Size = Blur Radius (px, assumed)', 'Iris Shape': 'BokehImage Flaps (Triangle 3 ... Decagon 10)',
             'Iris Rotation': 'BokehImage Angle', 'Iris Roundness': 'BokehImage Rounding', 'Blur Map': 'Mask input (luma)',
             'Specular Brightness/Threshold': 'not native: boost highlights before the blur (Math on luma) and compress after'},
     notes="Highlight bloom ('Specular') is the visible difference."))
A(_e('ae', 'Blur & Sharpen', 'Compound Blur', 'native',
     "CompositorNodeBokehBlur with the blur layer's luma in Mask (variable size), Size = Maximum Blur.", None,
     aliases=['复合模糊'], nodes=['CompositorNodeBokehBlur'], priority=3, fidelity='~85%'))
A(_e('ae', 'Blur & Sharpen', 'Bilateral Blur', 'native', "CompositorNodeBilateralblur (Size = Radius, Threshold).", None,
     aliases=['双向模糊', 'Smart Blur', '智能模糊'], nodes=['CompositorNodeBilateralblur'], priority=3, fidelity='~85%'))
A(_e('ae', 'Blur & Sharpen', 'Unsharp Mask', 'native',
     "out = img + Amount * (img - gaussian(img, sigma)), only where |img - blur| > Threshold: blur.gaussian + "
     "ShaderNodeMix SUBTRACT / ADD (RGBA) in a comp builder.", 'fx.register (comp wrapper) + blur.gaussian',
     aliases=['钝化蒙版', 'USM'], nodes=['CompositorNodeBlur', 'ShaderNodeMix', 'ShaderNodeMath'], fidelity='~95%',
     params={'Amount': 'percent / 100', 'Radius': 'sigma = Radius * k (Photoshop convention: Radius ~ sigma)',
             'Threshold': 'levels / 255 on the difference'}))
A(_e('ae', 'Blur & Sharpen', 'Sharpen', 'native', "CompositorNodeFilter Type 'Box Sharpen', Factor = Sharpen Amount / 100 (rough).",
     None, aliases=['锐化'], nodes=['CompositorNodeFilter'], priority=3, fidelity='~85%'))
A(_e('ae', 'Blur & Sharpen', 'Channel Blur', 'native',
     "CompositorNodeSeparateColor -> one CompositorNodeBlur per channel (calibrated sigma) -> CompositorNodeCombineColor.",
     'blur.gaussian per channel', aliases=['通道模糊'], nodes=['CompositorNodeSeparateColor', 'CompositorNodeBlur',
                                                             'CompositorNodeCombineColor'], priority=3, fidelity='~95%'))

# ---------------------------------------------------------------- Color Correction
A(_e('ae', 'Color Correction', 'Levels', 'kit',
     "Native alternative: ShaderNodeMapRange + ShaderNodeMath POWER per channel (the kit does exactly this in the material).",
     'fx.levels(in_black, in_white, gamma, out_black, out_white, r=1, g=1, b=1)',
     aliases=['色阶', 'Levels (Individual Controls)', '色阶（单独控件）'], nodes=['ShaderNodeMapRange', 'ShaderNodeMath'],
     priority=1, fidelity='~99%',
     params={'Channel': "RGB -> r=g=b=1; Red/Green/Blue -> stack one fx.levels per channel with only that flag 1; Alpha -> "
                        "fx.component_transfer(a=('table', v0..v64)) sampled from the same formula",
             'Input Black / Input White': 'value / 255 in 8 bpc, / 32768 in 16 bpc, as is in 32 bpc',
             'Gamma': 'gamma (same meaning: y = x ^ (1 / gamma))',
             'Output Black / Output White': 'value / 255 (8 bpc)',
             'Clip To Output Black / White': 'kit always clamps (AE default On)'},
     notes="Formula identical to AE Levels in 8/16 bpc. In 32 bpc AE does not clamp and works in linear light if the "
           "project is linearised; the kit works on sRGB code values."))
A(_e('ae', 'Color Correction', 'Curves', 'native',
     "CompositorNodeCurveRGB (comp stage, fx.register wrapper): mapping.curves[3] = RGB master, [0], [1], [2] = R, G, B; "
     "points (x/255, y/255); call mapping.update() after editing. Alternative fully inside the kit: fx.component_transfer "
     "with ('table', v0..vN) sampled from the AE curve (piecewise linear, N = 64 is within 1 code value).",
     'fx.component_transfer (table)', aliases=['曲线'], nodes=['CompositorNodeCurveRGB'], priority=1, fidelity='~97%',
     params={'RGB curve': 'curves[3] points', 'Red / Green / Blue curve': 'curves[0..2] points',
             'Alpha curve': "no native alpha curve: fx.component_transfer(a=('table', ...))"},
     notes="Both are smooth splines through the points but not the same spline: with 2-4 points the curves agree within "
           "a few code values; with steep S-curves sample the AE curve and use the table route. Apply order "
           "(master then channel) to be checked once.",
     custom_hint="fx.register('curves', 'comp', [Param('points', type='data')], builder) creating CompositorNodeCurveRGB."))
A(_e('ae', 'Color Correction', 'Hue/Saturation', 'native',
     "CompositorNodeHueSat (works in HSV): Hue = 0.5 + Master Hue / 360 (wrapped to 0..1), Saturation = 1 + Master "
     "Saturation / 100, Value 1. Lightness separately: L > 0 -> ShaderNodeMix MIX towards white, factor L/100; L < 0 -> "
     "towards black, factor -L/100. Per-colour ranges (Reds, Yellows...) -> CompositorNodeHueCorrect curves. Colorize -> "
     "fx.gradient_map([(0, black), (0.5, hsl(H, S, 50%)), (1, white)]).",
     'fx.hue_rotate is NOT the same (W3C matrix); fx.gradient_map for Colorize', aliases=['色相/饱和度', 'Hue Saturation'],
     nodes=['CompositorNodeHueSat', 'ShaderNodeMix', 'CompositorNodeHueCorrect'], priority=1, fidelity='~93%',
     params={'Master Hue': 'Hue = 0.5 + deg / 360', 'Master Saturation': 'Saturation = 1 + S / 100 (-100 -> grey)',
             'Master Lightness': 'mix to white / black by |L| / 100 (Photoshop formula)',
             'Channel Control / Channel Range': 'CompositorNodeHueCorrect: Hue/Sat/Value curves over hue',
             'Colorize, Colorize Hue / Saturation / Lightness': 'gradient_map 3 stops in HSL; lightness shifts the middle stop'},
     notes="AE saturation is HSL-based, the node is HSV: strongly saturated or bright colours drift a few percent."))
A(_e('ae', 'Color Correction', 'Tint', 'kit',
     "Linear in RGB, so one colour matrix is exact: out = (1 - a) c + a (D + L (Wt - D)), L = wr R + wg G + wb B.",
     'fx.color_matrix(matrix)', aliases=['色调'], nodes=[], priority=1, fidelity='~99%',
     params={'Map Black To': 'D (rgb 0..1)', 'Map White To': 'Wt (rgb 0..1)',
             'Amount to Tint': "a = percent / 100. Row c (c = R, G, B): m[c][j] = (1 - a) [c == j] + a (Wt_c - D_c) w_j for "
                               "j = R, G, B; m[c][3] = 0; m[c][4] = a D_c. Alpha row = identity. a = 1: fx.duotone(D, Wt)"},
     notes="Luma weights w assumed Rec.709 (.2126, .7152, .0722) like fx.duotone; if AE uses Rec.601 (.299, .587, .114) the "
           "mid-greys of saturated colours move by a few code values: check one frame."))
A(_e('ae', 'Color Correction', 'Brightness & Contrast', 'kit',
     "Legacy mode is linear: fx.brightness / fx.contrast. Non-legacy is a curve: CompositorNodeCurveRGB master curve.",
     'fx.brightness(amount), fx.contrast(amount)', aliases=['亮度和对比度', 'Brightness and Contrast'],
     nodes=['CompositorNodeCurveRGB'], fidelity='~90%',
     params={'Brightness': 'legacy: add B/255 (fx.color_matrix offsets); new: master curve mid-point lift',
             'Contrast': 'legacy: fx.contrast(1 + C/100); new: S curve', 'Use Legacy': 'picks the formula'},
     notes="New-mode curve shape not documented; estimate."))
A(_e('ae', 'Color Correction', 'Exposure', 'native',
     "CompositorNodeExposure (c * 2^stops, scene-linear).", None, aliases=['曝光度'], nodes=['CompositorNodeExposure'],
     priority=3, fidelity='~90%', notes='Kit layers are sRGB code values: linearise first or the result is too strong.'))
A(_e('ae', 'Color Correction', 'Color Balance', 'native',
     "CompositorNodeColorCorrection (shadows / midtones / highlights gain per channel, Midtones Start/End).", None,
     aliases=['色彩平衡'], nodes=['CompositorNodeColorCorrection'], fidelity='~85%',
     params={'Shadow/Midtone/Highlight Red/Green/Blue Balance': 'per-range Gain = 1 + v / 100 on that channel (approx.)',
             'Preserve Luminosity': 'renormalise luma with fx.color_matrix'}))
A(_e('ae', 'Color Correction', 'Lumetri Color', 'native',
     "Chain: Basic (exposure, contrast, highlights/shadows) -> CompositorNodeColorBalance 'Lift/Gamma/Gain' or ASC-CDL "
     "(Color Wheels) -> CompositorNodeCurveRGB (RGB Curves) -> CompositorNodeHueCorrect (Hue vs Sat / Hue vs Hue) -> "
     "fx.vignette.", 'fx.vignette, fx.saturate', aliases=['Lumetri 颜色'],
     nodes=['CompositorNodeColorBalance', 'CompositorNodeCurveRGB', 'CompositorNodeHueCorrect', 'CompositorNodeExposure'],
     fidelity='~85%', notes="Highlights/Shadows/Whites/Blacks sliders are tone curves of unknown shape: match by curves."))
A(_e('ae', 'Color Correction', 'Leave Color', 'native',
     "CompositorNodeChannelMatte (Color Space 'HSV', key channel H) around the kept hue -> mask; mix(grayscale, original, mask).",
     'fx.grayscale for the grey copy', aliases=['保留颜色'], nodes=['CompositorNodeChannelMatte', 'ShaderNodeMix'],
     priority=3, fidelity='~88%'))
A(_e('ae', 'Color Correction', 'Change to Color', 'native',
     "CompositorNodeHueCorrect: a hue-vs-hue curve bump at the From hue, width = Tolerance.", None,
     aliases=['更改为颜色', 'Change Color', '更改颜色'], nodes=['CompositorNodeHueCorrect'], priority=3, fidelity='~85%'))
A(_e('ae', 'Color Correction', 'Black & White', 'kit', "Per-hue weights are not native; Rec.709 grey is.", 'fx.grayscale(1)',
     aliases=['黑色和白色'], priority=3, fidelity='~88%', notes='AE weights Reds/Yellows/... separately; defaults differ from Rec.709.'))
A(_e('ae', 'Color Correction', 'Photo Filter', 'kit',
     "Multiply-like tint: out = lerp(c, c * F, density); Preserve Luminosity rescales to the original luma.",
     'fx.color_matrix(matrix)', aliases=['照片滤镜'], fidelity='~88%',
     params={'Filter / Color': 'F', 'Density': 'percent / 100',
             'Preserve Luminosity': 'diagonal matrix then luma renormalise (approx.)'}))
A(_e('ae', 'Color Correction', 'Channel Mixer', 'kit', "A 3 x 4 matrix plus constant: exactly feColorMatrix.",
     'fx.color_matrix(matrix)', aliases=['通道混合器'], fidelity='~99%',
     params={'Red-Red ... Blue-Const': 'm[out][in] = percent / 100; Const -> m[out][4] = percent / 100',
             'Monochrome': 'copy the Red row to all three rows'}))
A(_e('ae', 'Color Correction', 'Gamma/Pedestal/Gain', 'kit', "Per channel a * c ^ g + p.",
     "fx.component_transfer(r=('gamma', gain, gamma, pedestal), ...)", aliases=['灰度系数/基值/增益'], priority=3,
     fidelity='~97%'))
A(_e('ae', 'Color Correction', 'Auto Levels', 'custom', "No native histogram-driven grade.", 'fx.levels (keyed)',
     aliases=['自动色阶', 'Auto Contrast', '自动对比度', 'Auto Color', '自动颜色'], priority=3, fidelity='~90%',
     custom_hint="Measure each frame's black / white points in numpy (core.pixels on a pre-render), key fx.levels per frame."))
A(_e('ae', 'Color Correction', 'Selective Color', 'custom', "No native CMYK-range adjustment.", 'fx.register (shader)',
     aliases=['可选颜色'], priority=3, fidelity='~85%',
     custom_hint="fx.register shader stage: hue-range weights from max/min channel (Math nodes), then CMYK-style offsets."))
A(_e('ae', 'Color Correction', 'Vibrance', 'kit', "Saturation weighted by (1 - current saturation).", 'fx.saturate (approx.)',
     aliases=['自然饱和度'], priority=3, fidelity='~85%'))
A(_e('ae', 'Color Correction', 'Invert', 'kit', "Channel RGB: 1 - c.", 'fx.invert(1)', aliases=['反转'], fidelity='~99%',
     params={'Channel': 'RGB -> fx.invert; Alpha -> fx.component_transfer(a=("linear", -1, 1)); HLS/YIQ channels -> custom',
             'Blend With Original': 'fx.invert(1 - blend)'}))
A(_e('ae', 'Color Correction', 'Colorama', 'kit',
     "Input Phase = luminance -> Output Cycle colour ramp: fx.gradient_map(stops). Cycle repetitions = repeat the stops.",
     'fx.gradient_map(stops)', aliases=['彩色光'], fidelity='~92%',
     params={'Get Phase From': 'Intensity -> gradient_map (Rec.709 luma)', 'Output Cycle': 'stops (triangle positions)',
             'Cycle Repetitions': 'repeat the stop list n times over 0..1', 'Phase Shift': 'rotate stop positions (wrap)'},
     notes="Other phase sources (Hue, Saturation, Alpha) need a fx.register shader effect."))
A(_e('ae', 'Color Correction', 'CC Toner', 'kit', "Tritone / pentone = 3 or 5 stop gradient map.", 'fx.gradient_map(stops)',
     aliases=['CC 调色'], priority=3, fidelity='~95%'))
A(_e('ae', 'Color Correction', 'Shift Channels', 'kit', "Take each channel from another: a permutation matrix.",
     'fx.color_matrix(matrix)', aliases=['转换通道'], priority=3, fidelity='~99%'))

# ---------------------------------------------------------------- Distort
A(_e('ae', 'Distort', 'Turbulent Displace', 'native',
     _NOISE_COMP + " Two noises (offset W or Vector) give dx, dy -> ShaderNodeVectorMath -> CompositorNodeDisplace "
     "Displacement (px; +y UP, so dy_screen -> -dy).", 'fx.register (comp wrapper); fx.displace with a baked map is the static alternative',
     aliases=['湍流置换'], nodes=_NOISE_NODES + ('CompositorNodeDisplace',), priority=1, fidelity='~88%',
     params={'Displacement': 'Turbulent -> two independent fBM noises; Bulge -> one noise along the radial direction; '
                             'Twist -> rotation angle from noise (MapUV route); Horizontal/Vertical -> zero the other axis',
             'Amount': 'displacement px = (noise - 0.5) * 2 * Amount * k (k ~ 1, unmeasured)',
             'Size': 'noise Scale = 1 / Size (on pixel coordinates), i.e. one feature per ~Size px',
             'Offset (Turbulence)': 'ADD to the noise Vector (px / Size)', 'Complexity': 'Detail = Complexity - 1',
             'Evolution': 'W = Evolution_deg / 360 (one cycle per turn; Cycle Evolution -> 4D loop via cos/sin of W on two axes)',
             'Pinning': 'multiply the displacement by an edge mask (mask.rect feather) for Pin All Edges',
             'Antialiasing for Best Quality': "Displace Interpolation 'Bicubic'"},
     notes="Look-alike, not pixel-equal: AE's noise basis differs from Blender's Perlin. Judge by motion character and "
           "feature size; tune Amount by eye."))
A(_e('ae', 'Distort', 'Transform', 'kit',
     "Object transforms of the layer plane (location / rotation / scale about a pivot empty).",
     'anim.key_position(L, x, y, f, anchor=), anim.key_scale, anim.key_rotation, core.key_opacity',
     aliases=['变换', 'Transform (effect)'], nodes=['CompositorNodeCornerPin'], priority=1, fidelity='~99%',
     params={'Anchor Point': 'anchor=(x, y) frame px (anim.rig)',
             'Position': 'anim.key_position(L, x, y, f, anchor=a): AE semantics (where the anchor lands)',
             'Uniform Scale / Scale Height / Scale Width': 'anim.key_scale(L, w / 100, h / 100, f)',
             'Skew / Skew Axis': 'not a kit transform: CompositorNodeCornerPin with the sheared corners '
                                 '(x\' = x + tan(skew) * y along the axis rotated by Skew Axis)',
             'Rotation': 'anim.key_rotation(L, deg, f): both clockwise-positive on screen',
             'Opacity': 'core.key_opacity(L, percent / 100, f)',
             'Use Composition Shutter Angle / Shutter Angle': 'see Layer > Motion Blur'},
     notes="Interpolation: AE linear keys -> curve='linear'; Easy Ease -> see Layer > Easy Ease."))
A(_e('ae', 'Distort', 'Corner Pin', 'native',
     "CompositorNodeCornerPin in a comp builder (true projective warp). Corner sockets are NodeSocketVectorFactor2D, "
     "normalised to the frame with y UP (5.3 defaults: Upper Left (0, 1), Upper Right (1, 1), Lower Left (0, 0), Lower "
     "Right (1, 0)); Interpolation 'Bilinear' (or 'Bicubic'), Extension 'Clip'.", 'fx.register (comp wrapper)',
     aliases=['边角定位', 'CC Power Pin'], nodes=['CompositorNodeCornerPin'], priority=1, fidelity='~97%',
     params={'Upper Left / Upper Right / Lower Left / Lower Right': 'screen px (x, y) -> (x / W, 1 - y / H) of the FRAME '
                                                                   '(the layer pass is frame-sized, so the node warps the '
                                                                   'frame corners). AE pins move the LAYER corners: when the '
                                                                   'layer rect is not the frame, solve the homography H '
                                                                   '(rect corners -> pins, 8x8 linear solve in numpy) and give '
                                                                   'the node H(frame corners)',
             'Expansion (CC Power Pin)': 'grow the source quad before pinning'},
     notes="Do not deform the plane mesh instead: a 2-triangle quad gives an affine (bent-seam) warp, not a projective one.",
     custom_hint="fx.register('corner_pin', 'comp', 8 Params, builder) with keyable corners."))
A(_e('ae', 'Distort', 'Optics Compensation', 'native',
     "CompositorNodeLensdist Type 'Radial': Distortion > 0 barrel, < 0 pincushion; Fit on to fill the frame.",
     'fx.register (comp wrapper)', aliases=['光学补偿', 'Lens Distortion', '镜头扭曲'], nodes=['CompositorNodeLensdist'],
     priority=1, fidelity='~88%',
     params={'Field Of View (FOV)': 'Distortion = k * FOV (k unmeasured; match the displacement of a corner point)',
             'Reverse Lens Distortion': 'sign flip of Distortion', 'View Center': 'not native (always frame centre): '
                                                                                  'Translate before / after',
             'Optimal Pixels': 'Fit', 'Resize': 'Fit'},
     notes="AE's model is a field-of-view mapping, Blender's a polynomial; match at the corners and the centre, the "
           "middle radii can differ a few px. Do not use Dispersion for chromatic aberration (scales all channels)."))
A(_e('ae', 'Distort', 'Bulge', 'native',
     _MAPUV + " Bulge: r' = r * (1 - h * (1 - (r / R)^2)^2) inside radius R.", 'fx.register (comp wrapper)',
     aliases=['凸出'], nodes=_MAPUV_NODES, fidelity='~90%',
     params={'Horizontal / Vertical Radius': 'ellipse radii R in px', 'Bulge Center': 'centre px',
             'Bulge Height': 'h (negative = pinch); falloff shape is assumed', 'Taper Radius': 'falloff exponent'}))
A(_e('ae', 'Distort', 'Twirl', 'native',
     _MAPUV + " Twirl: theta' = theta + angle * (1 - r / R)^2 inside R.", 'fx.register (comp wrapper)',
     aliases=['旋转扭曲'], nodes=_MAPUV_NODES, fidelity='~90%',
     params={'Angle': 'degrees -> radians, sign: AE clockwise', 'Twirl Radius': 'R = radius % * min(W, H) / 200 (assumed)',
             'Twirl Center': 'centre px'}))
A(_e('ae', 'Distort', 'Spherize', 'native', _MAPUV + " Sphere map r' = R sin(r / R * pi / 2).", None,
     aliases=['球面化'], nodes=_MAPUV_NODES, priority=3, fidelity='~88%'))
A(_e('ae', 'Distort', 'Wave Warp', 'native',
     "Displacement along the wave normal: d = Height * wave(2 pi (s / Width - Speed * t)) where s = position along the "
     "Direction axis; CompositorNodeImageCoordinates -> ShaderNodeMath (SINE; triangle/square via ShaderNodeTexWave "
     "profile TRI / SAW or Math) -> CompositorNodeDisplace.", 'fx.register (comp wrapper)',
     aliases=['波形变形'], nodes=['CompositorNodeImageCoordinates', 'ShaderNodeMath', 'ShaderNodeTexWave', 'CompositorNodeDisplace'],
     fidelity='~95%',
     params={'Wave Type': 'Sine -> SINE; Square -> sign(sin); Triangle -> TRI; Sawtooth -> SAW; Noise -> ShaderNodeTexNoise',
             'Wave Height': 'px amplitude', 'Wave Width': 'px wavelength', 'Direction': 'deg (90 = waves travel right)',
             'Wave Speed': 'cycles per second -> phase per frame = speed / fps', 'Pinning': 'edge mask multiply',
             'Phase': 'degrees -> radians offset'}))
A(_e('ae', 'Distort', 'Ripple', 'native', _MAPUV + " Radial sine: r' = r + A sin(2 pi (r / lambda - v t)).", None,
     aliases=['波纹'], nodes=_MAPUV_NODES, priority=3, fidelity='~90%'))
A(_e('ae', 'Distort', 'Displacement Map', 'kit',
     "feDisplacementMap-equivalent; native core: CompositorNodeDisplace with a map image.",
     'fx.displace(map, scale_x, scale_y, channel_x, channel_y)', aliases=['置换图'], nodes=['CompositorNodeDisplace'],
     fidelity='~96%',
     params={'Displacement Map Layer': 'map = a PNG / data image of the map layer (pre-render it if animated)',
             'Use For Horizontal / Vertical Displacement': 'channel_x / channel_y (Red 0, Green 1, Blue 2, Alpha 3; '
                                                           'Luminance -> pre-convert the map)',
             'Max Horizontal / Vertical Displacement': 'scale = 2 * max (AE shifts by (v - 0.5) * 2 * max)',
             'Displacement Map Behavior': 'Stretch Map to Fit = the kit default (nearest stretch); Center / Tile -> prepare the map',
             'Edge Behavior (Wrap Pixels Around)': 'not supported (transparent outside)'},
     notes="Direction sign of AE vs SVG to check once (AE: positive = left/up?)."))
A(_e('ae', 'Distort', 'Offset', 'native',
     "CompositorNodeTranslate X/Y (px, +Y up) with Extension X/Y 'Repeat' (wrap-around); Blend With Original = mix.", None,
     aliases=['偏移'], nodes=['CompositorNodeTranslate'], fidelity='~99%',
     params={'Shift Center To': 'shift = target - layer centre (px; Transform +Y is up)'}))
A(_e('ae', 'Distort', 'Mirror', 'native', "CompositorNodeFlip + a half-plane mask along the Reflection Angle (rotate first).",
     None, aliases=['镜像'], nodes=['CompositorNodeFlip', 'CompositorNodeRotate'], priority=3, fidelity='~95%'))
A(_e('ae', 'Distort', 'Polar Coordinates', 'native', _MAPUV + " UV = (atan2(y, x) / 2 pi + 0.5, r / R) (ShaderNodeMath ARCTAN2).",
     None, aliases=['极坐标'], nodes=_MAPUV_NODES, priority=3, fidelity='~95%'))
A(_e('ae', 'Distort', 'Mesh Warp', 'custom', "No native Bezier-grid image warp.", 'fx.register (bake) or CompositorNodeMapUV',
     aliases=['网格变形', 'Bezier Warp', '贝塞尔曲线变形', 'Liquify', '液化'], nodes=['CompositorNodeMapUV'], priority=3,
     fidelity='~85%', custom_hint="Evaluate the warp grid in numpy into a UV image (core.data_image), feed CompositorNodeMapUV."))
A(_e('ae', 'Distort', 'Puppet Tool', 'native',
     "Subdivided layer plane + Modifier LATTICE or HOOK empties keyed per pin (mesh deform, UVs follow).", None,
     aliases=['操控点工具', 'Puppet Pin', '操控点'], nodes=['Modifier:LATTICE', 'Modifier:HOOK'], priority=3, fidelity='~85%',
     notes="Kit layers are planes, so mesh deformers apply; AE's rigidity solve is not reproduced."))
A(_e('ae', 'Distort', 'Magnify', 'native', "CompositorNodeTransform (scale about the centre) + mask.ellipse feathered.", None,
     aliases=['放大'], nodes=['CompositorNodeTransform'], priority=3, fidelity='~92%'))

# ---------------------------------------------------------------- Generate
A(_e('ae', 'Generate', 'Fill', 'kit',
     "Constant colour inside the layer alpha: a colour matrix with zero gains and the colour as offset.",
     'fx.color_matrix(matrix)', aliases=['填充'], nodes=[], priority=1, fidelity='~99%',
     params={'Color': 'C (rgb 0..1)', 'Opacity': "o: rows R, G, B: m[c][c] = 1 - o, m[c][4] = o * C_c; alpha row identity",
             'Invert': 'fill outside a mask -> mask.add_mask(..., invert=True)',
             'Fill Mask / All Masks': 'mask.add_mask on the layer (mode)', 'Horizontal / Vertical Feather': 'mask feather px'},
     notes="Exact on straight sRGB code values (the kit matrix acts on straight colour)."))
A(_e('ae', 'Generate', 'Stroke', 'kit',
     "Stroke along the mask path: a vector path layer with trim.",
     'shape.path_layer(name, d, stroke=color, stroke_width=size, linecap="round", trim=(s, e)); shape.key_trim',
     aliases=['描边'], priority=1, fidelity='~95%',
     params={'Path': 'd = the mask path as SVG path data (px)', 'Color': 'stroke colour', 'Brush Size': 'stroke_width = diameter px',
             'Brush Hardness': '< 100 %: fx.blur(sigma) on the path layer, sigma ~ (1 - hardness) * size / 4 (estimate)',
             'Opacity': 'opacity=', 'Start / End': 'trim=(start / 100, end / 100), keyed with shape.key_trim',
             'Spacing': '<= 15 %: continuous (default); larger: dashed dabs -> shape.path_layer(dasharray=...) (pending)',
             'Paint Style': 'On Original Image = above the layer; On Transparent = the path layer alone; Reveal Original '
                            'Image = core.matte(layer, path_layer)'},
     notes="AE draws round brush dabs; a round-capped stroke is the same at default spacing."))
A(_e('ae', 'Generate', 'Gradient Ramp', 'kit',
     "Linear: core.gradient_layer with endpoints. Radial: shape.radial_gradient_layer with an explicit radius.",
     'core.gradient_layer(name, rect, stops, endpoints=(x1, y1, x2, y2)); shape.radial_gradient_layer(name, rect, stops, '
     'shape="circle", size=(r, r), center=(cx, cy))', aliases=['梯度渐变', 'Ramp', '渐变'], priority=1, fidelity='~98%',
     params={'Start of Ramp / End of Ramp': 'endpoints relative to the rect top-left (px); radial: centre = start, '
                                            'r = |end - start|',
             'Start Color / End Color': "stops=[(0, start), (1, end)]",
             'Ramp Shape': 'Linear Ramp -> gradient_layer; Radial Ramp -> radial_gradient_layer',
             'Ramp Scatter': 'dither noise: a grain layer at very low opacity (or ignore: <1 code value)',
             'Blend With Original': 'the effect replaces the layer picture: build the ramp as its own layer clipped to the '
                                    'layer (comp.clip_to_below, pending) or core.matte(ramp, layer); blend % = ramp opacity'},
     notes="Both interpolate sRGB code values in 8/16 bpc (same as the kit). AE 32 bpc linear projects blend in linear light."))
A(_e('ae', 'Generate', '4-Color Gradient', 'native',
     "core.shader_layer: inverse-distance weights w_i = 1 / d_i^p of the four points, colour = sum(w_i C_i) / sum(w_i).",
     'core.shader_layer(name, rect, build)', aliases=['四色渐变'], nodes=['ShaderNodeMath', 'ShaderNodeVectorMath'],
     fidelity='~85%', params={'Points 1-4 / Colors 1-4': 'p_i, C_i', 'Blend': 'exponent p (unknown mapping)',
                              'Jitter': 'dither noise'}))
A(_e('ae', 'Generate', 'Cell Pattern', 'native',
     "ShaderNodeTexVoronoi on pixel coordinates (core.shader_layer): feature F1 (Bubbles), DISTANCE_TO_EDGE (Plates / "
     "Crystals), SMOOTH_F1 (smooth variants); Evolution = W (4D).", 'core.shader_layer(name, rect, build)',
     aliases=['单元格图案'], nodes=['ShaderNodeTexVoronoi', 'ShaderNodeMapRange'], fidelity='~85%',
     params={'Cell Pattern': 'feature as above', 'Size': 'Scale = 1 / Size px', 'Contrast / Overflow': 'ShaderNodeMapRange (clamp)',
             'Disperse': 'Randomness', 'Evolution': 'W = deg / 360', 'Offset': 'vector offset'}))
A(_e('ae', 'Generate', 'Grid', 'kit', "A batch of rectangles = one mask; or Math fract on pixel coordinates.",
     'mask.bars_layer(name, rects, color)', aliases=['网格'], fidelity='~98%',
     params={'Anchor / Corner / Width & Height': 'line rects (x, y, w, h) every cell', 'Border': 'line thickness px',
             'Feather': 'mask feather', 'Invert Grid': 'invert=True'}))
A(_e('ae', 'Generate', 'Checkerboard', 'native', "ShaderNodeTexChecker on pixel coordinates scaled by 1 / (2 * size).",
     'core.shader_layer', aliases=['棋盘'], nodes=['ShaderNodeTexChecker'], priority=3, fidelity='~98%'))
A(_e('ae', 'Generate', 'Circle', 'kit', "Ring or disc.", 'core.ring_layer / mask.ellipse', aliases=['圆形'], priority=3,
     fidelity='~98%', params={'Radius / Edge / Thickness': 'r, width', 'Feather': 'mask feather'}))
A(_e('ae', 'Generate', 'Ellipse', 'kit', "Elliptical ring: mask.ellipse minus a smaller mask.ellipse (mode subtract).",
     'mask.add_mask(L, "ellipse", ...)', aliases=['椭圆'], priority=3, fidelity='~95%'))
A(_e('ae', 'Generate', 'Beam', 'kit', "Straight stroke with keyed endpoints; glow from fx.glow.",
     'core.line_layer + core.key_line; fx.glow', aliases=['光束'], priority=3, fidelity='~90%',
     notes="AE beam tapers (start/end thickness): use shape.path_layer polygon for a taper."))
A(_e('ae', 'Generate', 'Lens Flare', 'custom',
     "Glare Ghosts / Streaks only approximate a flare from bright pixels.", 'core.image_layer / shape.radial_gradient_layer + blend="screen"',
     aliases=['镜头光晕'], nodes=['CompositorNodeGlare'], fidelity='~75%',
     custom_hint="Place flare elements (radial gradients, rings, hexagons) along the line from the flare centre through the "
                 "frame centre at fixed ratios, blend 'screen'; key the centre."))
A(_e('ae', 'Generate', 'CC Light Rays', 'native',
     "CompositorNodeGlare Type 'Sun Beams' (Sun Position = centre normalised, Size = ray length).", 'fx.register (comp wrapper)',
     aliases=['CC 光线'], nodes=['CompositorNodeGlare'], fidelity='~85%',
     params={'Intensity': 'Strength', 'Center': 'Sun Position (x / W, 1 - y / H)', 'Radius': 'Size (relative)',
             'Warp Softness': 'blur.gaussian before the glare'}))
A(_e('ae', 'Generate', 'CC Light Sweep', 'kit',
     "A soft linear band (core.gradient_layer 3 stops) moving across, clipped to the layer, blend 'screen' or 'color-dodge'.",
     'core.gradient_layer + core.matte(sweep, layer) + core.key_position', aliases=['CC 扫光'], fidelity='~90%'))
A(_e('ae', 'Generate', 'Radio Waves', 'kit', "Rings born at intervals with keyed radius and opacity.",
     'core.ring_layer + core.key_ring; anim.stagger (pending)', aliases=['无线电波'], priority=3, pending=True, fidelity='~90%'))
A(_e('ae', 'Generate', 'Write-on', 'kit', "Draw-on of a stroke path.", 'shape.key_trim', aliases=['书写', 'Vegas', '勾画'],
     priority=3, fidelity='~92%', notes="Vegas segments need dashes: shape.path_layer(dasharray=...) (pending)."))
A(_e('ae', 'Generate', 'Audio Spectrum', 'custom', "No native FFT-to-bars.", 'mask.bars_layer + core.key_table',
     aliases=['音频频谱', 'Audio Waveform', '音频波形'], priority=3, fidelity='~85%',
     custom_hint="numpy FFT of audio.read_wav per frame -> bar heights -> mask.bars_layer rects keyed per frame."))
A(_e('ae', 'Generate', 'Advanced Lightning', 'custom', "No native lightning generator.", 'shape.path_layer + fx.glow',
     aliases=['高级闪电'], priority=3, fidelity='~80%',
     custom_hint="Midpoint-displacement polyline in Python (seeded per frame) -> path_layer stroke -> fx.glow."))
A(_e('ae', 'Generate', 'Scribble', 'custom', "Zig-zag fill path generation.", 'shape.path_layer + shape.key_trim',
     aliases=['涂写'], priority=3, fidelity='~85%', custom_hint="Generate the hatch polyline in Python, stroke + trim."))

# ---------------------------------------------------------------- Keying (brief)
A(_e('ae', 'Keying', 'Keylight', 'native', "CompositorNodeKeying (Key Color, Black/White Level, Despill).", None,
     aliases=['Keylight (1.2)'], nodes=['CompositorNodeKeying'], priority=3, fidelity='~85%'))
A(_e('ae', 'Keying', 'Color Key', 'native', "CompositorNodeChromaMatte or CompositorNodeColorMatte.", None,
     aliases=['颜色键'], nodes=['CompositorNodeChromaMatte', 'CompositorNodeColorMatte'], priority=3, fidelity='~85%'))
A(_e('ae', 'Keying', 'Luma Key', 'native', "CompositorNodeLumaMatte (Minimum / Maximum).", 'core.matte(mode="luma")',
     aliases=['亮度键', 'Extract', '提取'], nodes=['CompositorNodeLumaMatte'], priority=3, fidelity='~90%'))
A(_e('ae', 'Keying', 'Linear Color Key', 'native', "CompositorNodeDistanceMatte.", None, aliases=['线性颜色键'],
     nodes=['CompositorNodeDistanceMatte'], priority=3, fidelity='~85%'))
A(_e('ae', 'Keying', 'Difference Matte', 'native', "CompositorNodeDiffMatte.", None, aliases=['差值遮罩'],
     nodes=['CompositorNodeDiffMatte'], priority=3, fidelity='~85%'))
A(_e('ae', 'Keying', 'Advanced Spill Suppressor', 'native', "CompositorNodeColorSpill.", None,
     aliases=['高级溢出抑制器', 'Spill Suppressor', '溢出抑制'], nodes=['CompositorNodeColorSpill'], priority=3, fidelity='~85%'))

# ---------------------------------------------------------------- Matte
A(_e('ae', 'Matte', 'Simple Choker', 'native',
     "CompositorNodeDilateErode Type 'Distance' on the alpha, Size = -Choke (px; negative erodes). Kit wrapper pending.",
     'fx.morphology(radius, operator="erode" | "dilate") (pending)', aliases=['简单阻塞工具', 'Matte Choker', '遮罩阻塞工具'],
     nodes=['CompositorNodeDilateErode'], pending=True, fidelity='~92%',
     params={'Choke Matte': '> 0 erode by n px, < 0 dilate', 'Gray Level Softness (Matte Choker)': "Type 'Feather'"}))
A(_e('ae', 'Matte', 'Refine Soft Matte', 'custom', "No native edge-aware matte refinement.", None,
     aliases=['调整柔和遮罩', 'Refine Hard Matte', '调整实边遮罩'], priority=3, fidelity='~80%',
     custom_hint="Guided-filter in numpy via a bake effect."))

# ---------------------------------------------------------------- Noise & Grain
A(_e('ae', 'Noise & Grain', 'Fractal Noise', 'native',
     "core.shader_layer with ShaderNodeTexNoise on pixel coordinates (or the compositor version: " + _NOISE_COMP + ")",
     'core.shader_layer(name, rect, build); core.pixel_xy(g, where)', aliases=['分形杂色', 'Turbulent Noise', '湍流杂色'],
     nodes=('ShaderNodeTexNoise', 'ShaderNodeMapRange', 'ShaderNodeVectorMath', 'ShaderNodeMath', 'ShaderNodeValToRGB'),
     priority=1, fidelity='~85%',
     params={'Fractal Type': "Basic -> noise_type 'FBM'; Turbulent Smooth / Sharp -> abs(2 n - 1) (Math ABSOLUTE) or "
                             "'RIDGED_MULTIFRACTAL' inverted; Dynamic / Max / Rocky -> 'HYBRID_MULTIFRACTAL' (look match only)",
             'Noise Type': 'Spline / Soft Linear -> default smooth Perlin; Block -> floor the coordinates first',
             'Invert': 'MapRange to 1..0', 'Contrast': 'MapRange around 0.5: out = (n - 0.5) * Contrast / 100 + 0.5 + Brightness / 100',
             'Brightness': 'see Contrast', 'Overflow': 'Clip -> MapRange clamp on; Wrap Back -> Math PINGPONG',
             'Transform: Scale / Scale Width / Height': 'Scale = 100 / (Scale% * base); base ~ 100 px per feature at 100 % (look)',
             'Transform: Rotation / Offset Turbulence': 'ShaderNodeVectorMath rotate / ADD on coordinates (px / scale)',
             'Perspective Offset': 'ignore', 'Complexity': 'Detail = Complexity - 1 (octaves)',
             'Sub Influence (%)': 'Roughness = Sub Influence / 100', 'Sub Scaling': 'Lacunarity = 100 / Sub Scaling (56 -> 1.79)',
             'Sub Rotation / Sub Offset': 'not native (all octaves share orientation)',
             'Evolution': 'noise_dimensions 4D, W = Evolution_deg / 360 * s (s ~ 1)',
             'Cycle Evolution / Cycle (in Revolutions)': 'loop: W on a circle: 5D not available -> use 4D with Vector + '
                                                         '(cos, sin)(2 pi t / T) * R offset',
             'Random Seed': 'add a constant to W', 'Opacity / Blending Mode': 'layer opacity / blend='},
     notes="Look-alike: feature size, octave mix and motion match, pixels do not (different noise basis). Judge with "
           "frequency / histogram similarity, not per-pixel MAE."))
A(_e('ae', 'Noise & Grain', 'Add Grain', 'native', _GRAIN_RECIPE, 'core.shader_layer; grain.grain_layer (feTurbulence) as a coarser alternative',
     aliases=['添加颗粒', 'Grain'], nodes=_GRAIN_NODES, priority=1, fidelity='~85%',
     params={'Viewing Mode': 'Final Output', 'Preset': 'pick Intensity / Size / Softness by eye',
             'Intensity': 'overlay layer opacity (1.0 ~ AE default look)', 'Size': 'grain cell px (coordinate scale)',
             'Softness': 'sigma px of a blur on the noise', 'Aspect Ratio': 'scale x vs y differently',
             'Channel Intensities / Size': 'separate R/G/B noises with different opacity / scale',
             'Color: Monochromatic / Saturation / Tint': 'one noise for all channels; saturation via fx.saturate on the grain',
             'Application: Blending Mode / Shadows / Midtones / Highlights': 'overlay vs soft-light; tonal weights -> '
                                                                              'multiply the grain by a ramp of the picture luma',
             'Animation: Animation Speed': 'new W every k frames (k = fps / (fps * speed))',
             'Random Seed': 'W offset'},
     notes="Statistical match only. AE grain is film-scanned profiles; check by histogram/spectrum, not MAE."))
A(_e('ae', 'Noise & Grain', 'Noise', 'native', "ShaderNodeTexWhiteNoise per pixel per frame (W = frame), added at Amount.",
     'core.shader_layer', aliases=['杂色'], nodes=['ShaderNodeTexWhiteNoise', 'ShaderNodeMix'], fidelity='~90%',
     params={'Amount of Noise': 'mix factor', 'Noise Type (Use Color Noise)': 'three noises vs one', 'Clipping': 'clamp'}))
A(_e('ae', 'Noise & Grain', 'Median', 'custom', "No native median filter (Despeckle / Bilateral differ).", 'fx.register (bake)',
     aliases=['中间值', 'Dust & Scratches', '蒙尘与划痕'], nodes=['CompositorNodeDespeckle'], priority=3, fidelity='~85%',
     custom_hint="numpy median over a (2r+1)^2 window (sliding views) in a bake effect."))
A(_e('ae', 'Noise & Grain', 'Remove Grain', 'native', "CompositorNodeDenoise (OIDN) or CompositorNodeBilateralblur.", None,
     aliases=['移除颗粒', 'Reduce Noise'], nodes=['CompositorNodeDenoise', 'CompositorNodeBilateralblur'], priority=3,
     fidelity='~80%'))

# ---------------------------------------------------------------- Perspective
A(_e('ae', 'Perspective', 'Drop Shadow', 'kit',
     "Native core: alpha -> colour -> CompositorNodeBlur (calibrated) -> CompositorNodeTranslate -> under the layer.",
     'fx.drop_shadow(dx, dy, blur, color)', aliases=['投影'], nodes=['CompositorNodeBlur', 'CompositorNodeTranslate'],
     priority=1, fidelity='~96%',
     params={'Shadow Color': "color (rgb)", 'Opacity': "colour alpha = Opacity / 100 (e.g. 'rgba(0,0,0,.5)')",
             'Direction': 'AE 0 deg = up, clockwise: dx = Distance * sin(Direction), dy = -Distance * cos(Direction) '
                          '(screen y down; 135 deg -> down-right)',
             'Distance': 'see Direction (px)', 'Softness': 'blur = sigma = Softness * k. ' + _MEASURE_SIGMA,
             'Shadow Only': 'not a flag: hide the layer and keep the shadow -> core.matte trick or render the shadow as its '
                            'own layer (copy of the layer with fx.color_matrix fill + fx.blur, offset)'},
     notes="Geometry and colour exact; Softness->sigma factor is the only unknown."))
A(_e('ae', 'Perspective', 'Radial Shadow', 'custom', "Shadow scaled away from a point light.", 'fx.drop_shadow + anim.key_scale on a copy',
     aliases=['径向阴影'], priority=3, fidelity='~85%',
     custom_hint="Copy the layer, fill black (fx.color_matrix), scale about the light point by (d + Distance) / d, blur."))
A(_e('ae', 'Perspective', 'Bevel Alpha', 'native',
     "Blur the alpha (blur.gaussian), take its gradient along the light angle (two offset copies, ShaderNodeMath SUBTRACT), "
     "light = dot -> add highlight / shadow (ShaderNodeMix ADD / MULTIPLY) inside the alpha.", 'fx.register (comp wrapper)',
     aliases=['斜面 Alpha', 'Bevel Edges', '边缘斜面'], nodes=['CompositorNodeBlur', 'CompositorNodeTranslate', 'ShaderNodeMath',
                                                               'ShaderNodeMix'], fidelity='~80%'))
A(_e('ae', 'Perspective', 'CC Sphere', 'custom', "A real textured UV sphere / cylinder.", 'gltf.gltf_layer (a 3D scene as a layer)',
     aliases=['CC 球体', 'CC Cylinder', 'CC 圆柱体'], priority=3, fidelity='~85%',
     custom_hint="Export / build a sphere with the layer as texture; render as a layer (gltf.gltf_layer) or bake frames."))

# ---------------------------------------------------------------- Simulation
A(_e('ae', 'Simulation', 'CC Particle World', 'kit',
     "Deterministic numpy particle model baked per frame (no native 2D particle look; Blender particles are 3D).",
     'particles.emitter_layer(name, rect, frames, rate=, emitter=, speed=, direction=, spread=, gravity=, life=, size=, '
     'color=, shape=, mix=)', aliases=['CC 粒子仿真世界', 'CC Particle Systems II', 'CC 粒子系统 II', 'Particular'],
     priority=1, pending=True, fidelity='~85%',
     params={'Birth Rate': 'rate (particles / frame) = Birth Rate * k (AE unit is per second-ish; match the count)',
             'Longevity (sec)': 'life = Longevity * fps', 'Producer Position / Radius X,Y,Z': "emitter=('rect', ...) or ('point', x, y)",
             'Physics: Animation': 'Explosive -> direction="radial", spread 360; Direction Axis -> direction / spread',
             'Velocity': 'speed px / frame (scale unknown: AE world units)', 'Gravity': 'gravity px / frame^2',
             'Resistance': 'drag', 'Particle Type': "Line -> shape='streak'; Faded Sphere -> 'circle' + fx.blur; Textured -> sprite=",
             'Birth / Death Size': "size=[(0, birth), (1, death)]", 'Opacity Map': "alpha=[(t, a), ...]",
             'Birth / Death Color': "color_life=[(0, c0), (1, c1)]", 'Transfer Mode': "mix='add' for Add, else 'over'"},
     notes="3D camera / depth of CC Particle World is not modelled (2D emitter). Look-alike, seed differs."))
A(_e('ae', 'Simulation', 'CC Rainfall', 'kit', "Streak particles falling, slight wind angle.",
     'particles.emitter_layer(shape="streak", direction=90+wind, ...)', aliases=['CC 下雨', 'CC Snowfall', 'CC 下雪'],
     pending=True, fidelity='~85%'))
A(_e('ae', 'Simulation', 'Particle Playground', 'kit', "Grid / cannon emitters.", 'particles.emitter_layer',
     aliases=['粒子运动场'], priority=3, pending=True, fidelity='~80%'))
A(_e('ae', 'Simulation', 'Shatter', 'custom', "No native 2D shatter.", 'core.poly_layer per shard + anim keys',
     aliases=['碎片', 'CC Pixel Polly', 'CC 像素多边形'], priority=3, fidelity='~80%',
     custom_hint="Voronoi cells (scipy-free: numpy nearest seed) -> one poly_layer per cell textured by core.matte of the "
                 "layer, animate position / rotation with gravity."))
A(_e('ae', 'Simulation', 'Card Dance', 'custom', "3D cards / caustics / foam / wave world have no 2D equivalent.", None,
     aliases=['卡片动画', 'Caustics', '焦散', 'Foam', '泡沫', 'Wave World', '波形环境'], priority=3, fidelity='~70%',
     custom_hint="GN Instance on Points of planes textured with the layer (Card Dance) or a bake effect."))

# ---------------------------------------------------------------- Stylize
A(_e('ae', 'Stylize', 'Glow', 'native', _GLOW_RECIPE, 'blur.gaussian inside fx.register (comp wrapper); fx.glow is a different, '
     'alpha-based outer glow', aliases=['发光', 'Deep Glow'], nodes=_GLOW_NODES, priority=1, fidelity='~93%',
     params={'Glow Based On': 'Color Channels -> mask from luma of the colour; Alpha Channel -> mask from alpha',
             'Glow Threshold': 'threshold = percent / 100 (on code values)', 'Glow Radius': 'sigma = Radius * k. ' + _MEASURE_SIGMA,
             'Glow Intensity': 'multiply the blurred glow by Intensity before the add',
             'Composite Original': 'Behind (default) -> glow added onto the original (the recipe); On Top -> original '
                                   'composited over the glow (AlphaOver, original on top); None -> the glow alone',
             'Glow Operation': 'Add -> ShaderNodeMix ADD; Screen -> SCREEN; Lighten -> LIGHTEN',
             'Glow Colors': 'Original -> the blurred picture colour; A & B -> ShaderNodeValToRGB(A, B) on the glow luma',
             'Color Looping / Midpoint': 'ramp stops', 'Glow Dimensions': 'blur (sx, 0) / (0, sy)'},
     notes="AE Glow adds blurred highlights in the layer's own colours; fx.glow is a coloured halo under the alpha. A "
           "two-radius stack (small + large sigma) matches 'Deep Glow'-style falloff better than one Gaussian.",
     custom_hint="Wrap once as fx.register('ae_glow', 'comp', [threshold, radius, intensity, ...]) and reuse; candidate "
                 "for a kit addition."))
A(_e('ae', 'Stylize', 'Mosaic', 'kit', "Native core: CompositorNodePixelate (exact block mean, one integer size).",
     'fx.pixelate((cx, cy))', aliases=['马赛克'], nodes=['CompositorNodePixelate'], priority=1, fidelity='~97%',
     params={'Horizontal Blocks / Vertical Blocks': 'cx = round(W_layer / blocks_h), cy = round(H_layer / blocks_v) (px)',
             'Sharp Colors': 'Off = cell mean (the kit); On = centre sample -> custom (bake) or accept the mean'},
     notes="AE fits exactly N blocks across the layer (fractional cell size); the kit needs whole-pixel cells anchored at "
           "the frame top-left, so the last column can be narrower. Pick a layer size divisible by the block count."))
A(_e('ae', 'Stylize', 'Posterize', 'kit', "Native alternative: CompositorNodePosterize (Steps).", 'fx.posterize(levels)',
     aliases=['色调分离'], nodes=['CompositorNodePosterize'], priority=1, fidelity='~99%',
     params={'Level': 'levels = Level (AE: c = floor(c * N) / (N - 1), clamped: the kit formula)'},
     notes="Values exactly on a bin edge may round either way (half-float)."))
A(_e('ae', 'Stylize', 'Threshold', 'kit', "Luma > level -> white.", 'fx.threshold(level, softness=0)', aliases=['阈值'],
     fidelity='~98%', params={'Level': 'level = Level / 255'}, notes='AE luma weights assumed Rec.709.'))
A(_e('ae', 'Stylize', 'Find Edges', 'native', "CompositorNodeFilter Type 'Sobel' (or 'Laplace'), then invert for AE's look.",
     'fx.invert', aliases=['查找边缘'], nodes=['CompositorNodeFilter'], fidelity='~85%',
     params={'Invert': 'AE default shows dark edges on white: fx.invert after the filter', 'Blend With Original': 'mix'}))
A(_e('ae', 'Stylize', 'Emboss', 'native', "CompositorNodeFilter Type 'Shadow' (emboss kernel) + grey offset.", None,
     aliases=['浮雕', 'Color Emboss', '彩色浮雕'], nodes=['CompositorNodeFilter'], priority=3, fidelity='~80%'))
A(_e('ae', 'Stylize', 'Strobe Light', 'kit', "Keyed fill / opacity on every n-th frame (hard cuts).",
     'core.key_table(opacity_socket, {f: v}) / core.show', aliases=['闪光灯'], priority=3, fidelity='~97%'))
A(_e('ae', 'Stylize', 'Scatter', 'native', "CompositorNodeDisplace driven by ShaderNodeTexWhiteNoise (px jitter).", None,
     aliases=['散布'], nodes=['CompositorNodeDisplace', 'ShaderNodeTexWhiteNoise'], priority=3, fidelity='~85%'))
A(_e('ae', 'Stylize', 'Cartoon', 'native', "CompositorNodeKuwahara (painterly flattening) + fx.posterize + edge lines from Filter Sobel.",
     'fx.posterize', aliases=['卡通', 'Brush Strokes', '画笔描边'], nodes=['CompositorNodeKuwahara', 'CompositorNodeFilter'],
     priority=3, fidelity='~75%'))
A(_e('ae', 'Stylize', 'Roughen Edges', 'native',
     "Alpha -> CompositorNodeDisplace with ShaderNodeTexNoise offsets -> fx.threshold-like sharpening of alpha (Math).", None,
     aliases=['毛边'], nodes=['CompositorNodeDisplace', 'ShaderNodeTexNoise', 'ShaderNodeMath'], fidelity='~80%',
     params={'Border': 'displacement px', 'Edge Sharpness': 'alpha contrast', 'Scale / Complexity / Evolution': 'noise as Fractal Noise'}))
A(_e('ae', 'Stylize', 'Motion Tile', 'native', "CompositorNodeTransform Extension 'Repeat' (no Mirror extension in 5.3).", None,
     aliases=['动态拼贴'], nodes=['CompositorNodeTransform'], priority=3, fidelity='~90%',
     notes="Mirror Edges: tile a 2x2 flipped copy (CompositorNodeFlip) first."))
A(_e('ae', 'Stylize', 'CC Kaleida', 'native', "ShaderNodeRadialTiling (or MapUV with angle fold) on the coordinates.", None,
     aliases=['CC 万花筒', 'Kaleidoscope'], nodes=['ShaderNodeRadialTiling', 'CompositorNodeMapUV'], priority=3, fidelity='~80%'))
A(_e('ae', 'Stylize', 'Chromatic Aberration (RGB split)', 'kit',
     "Native core: CompositorNodeSeparateColor -> CompositorNodeTranslate per channel -> CompositorNodeCombineColor "
     "(the kit does this; not Lens Distortion dispersion).", 'fx.chromatic_aberration(amount, angle)',
     aliases=['色差', 'RGB 分离', 'Channel Shift'], nodes=['CompositorNodeSeparateColor', 'CompositorNodeTranslate',
                                                         'CompositorNodeCombineColor'], priority=1, fidelity='~98%',
     params={'per-channel Transform position (AE recipe: Shift Channels + Transform on R and B copies)':
                 'amount = |offset| px, angle = direction (red goes -amount, blue +amount)',
             'radial (scale-based) split': 'not this effect: scale R / B copies about the centre (anim.key_scale on '
                                           'channel copies via fx.color_matrix isolation + blend "screen")'},
     notes="AE has no single built-in: the usual recipe is three channel copies. Linear split is exact; radial split needs "
           "the copy route."))

# ---------------------------------------------------------------- Time
A(_e('ae', 'Time', 'Echo', 'kit',
     "No native temporal access in the compositor: N time-shifted copies of the source, each faded, composited with the "
     "operator.", 'comp.precomp(name, build, rect, frames, offset=-k*dt) per echo (pending); sequence.sequence_layer(offset=) '
     'for image sequences; video.video_layer(offset=)', aliases=['残影', 'Trails'], priority=1, pending=True, fidelity='~95%',
     params={'Echo Time (seconds)': 'dt_frames = Echo Time * fps (negative = past -> offset each copy by -k * dt)',
             'Number Of Echoes': 'N copies k = 1..N (plus the original)',
             'Starting Intensity': 'I0: opacity of the original', 'Decay': 'copy k opacity = I0 * Decay^k',
             'Echo Operator': "Add -> blend='screen' approximates (no 'add' blend in the kit: see Layer > Add); Maximum -> "
                              "'lighten'; Minimum -> 'darken'; Screen -> 'screen'; Composite In Back -> z below, normal; "
                              "Composite In Front -> z above, normal; Blend -> each copy opacity 1/(N+1)"},
     notes="Exact for keyed layers (keys shifted) and sequences; use blend='add' for AE's Add operator.",
     custom_hint="For layers with keys only: duplicate the layer and shift its keys by k * dt (plain Python on the F-curves)."))
A(_e('ae', 'Time', 'Posterize Time', 'native',
     "F-curve modifier STEPPED on every animated F-curve of the layer: frame_step = fps / Frame Rate, frame_offset = 0.",
     'core.set_interpolation(target, "CONSTANT") is NOT the same (holds keys, not frames)', aliases=['色调分离时间'],
     nodes=['FModifier:STEPPED'], priority=1, fidelity='~99%',
     params={'Frame Rate': 'frame_step = scene fps / Frame Rate (e.g. 30 / 12 = 2.5 is allowed: Stepped takes floats); '
                           'use_frame_start / frame_offset to align the phase with AE (AE holds from the layer in-point)'},
     notes="Video / sequence layers: the source frame index must be stepped too -> video.timeline / sequence.timeline "
           "with a stepped mapping (round down to the step)."))
A(_e('ae', 'Time', 'Time Displacement', 'custom', "Per-pixel time offset needs many source frames at once.",
     'fx.register (bake) reading neighbour frames', aliases=['时间置换'], priority=3, fidelity='~90%',
     custom_hint="Bake effect: load the source sequence frames f - maxshift .. f, pick per pixel by the map value."))
A(_e('ae', 'Time', 'Timewarp', 'custom', "Optical-flow retiming is not native.", None,
     aliases=['时间扭曲', 'Pixel Motion Blur', '像素运动模糊'], priority=3, fidelity='~80%',
     custom_hint="Frame blending (mean of neighbour frames) in a bake effect; real flow needs an external tool."))

# ---------------------------------------------------------------- Transition
A(_e('ae', 'Transition', 'Linear Wipe', 'kit',
     "Linear gradient mask (1 -> 0 over Feather px) whose edge moves with the completion.",
     'mask.add_mask(L, "gradient", p1=, p2=) -> Mask; Mask.key_offset(dx, dy, f)', aliases=['线性擦除'],
     priority=1, fidelity='~98%',
     params={'Transition Completion': "c = percent / 100. Edge travels along the wipe direction u over the layer's extent "
                                      "D = |w * u_x| + |h * u_y| (+ Feather): edge position s = s0 + c * (D + F)",
             'Wipe Angle': 'AE 0 deg = wipes from bottom to top? AE default 90 deg wipes left -> right: direction u = '
                           '(sin a, -cos a) in screen px (assumed; check one frame)',
             'Feather': 'p2 - p1 = Feather px along u (Feather 0 -> 1 px to keep it anti-aliased)'},
     notes="Equivalent formula; only the angle convention needs one visual check."))
A(_e('ae', 'Transition', 'Radial Wipe', 'native',
     _WIPE_COMP + " Coverage: phi = atan2 of (p - centre) measured clockwise from Start Angle (ShaderNodeMath ARCTAN2, "
     "MODULO 2 pi), visible where phi > c * 2 pi (Clockwise) with a soft edge (phi - c 2 pi) / feather_angle.",
     'fx.register (comp wrapper)', aliases=['径向擦除', 'Clock Wipe'], nodes=_WIPE_NODES, priority=1, fidelity='~97%',
     params={'Transition Completion': 'c = percent / 100', 'Start Angle': 'deg, 0 = 12 o\'clock, clockwise',
             'Wipe Center': 'px', 'Wipe': 'Clockwise / Counterclockwise (sign) / Both (|phi| symmetric, half speed each)',
             'Feather': 'px at the edge -> angle feather = Feather / r (varies with radius like AE)'},
     notes="Mind the GPU MODULO quirk of compositor Math (docs/notes/compositor_nodes.md): avoid exact multiples.",
     custom_hint="fx.register('radial_wipe', 'comp', [completion, start_angle, cx, cy, feather, direction], builder)."))
A(_e('ae', 'Transition', 'Venetian Blinds', 'native',
     _WIPE_COMP + " Coverage: s = coordinate across the slats (rotate by Direction), t = (s mod Width) / Width; visible "
     "where t > c (soft edge over Feather px).", 'fx.register (comp wrapper); mask.bars_layer for a static slat set',
     aliases=['百叶窗'], nodes=_WIPE_NODES, priority=1, fidelity='~97%',
     params={'Transition Completion': 'c = percent / 100', 'Direction': 'deg (0 = horizontal slats closing vertically; check once)',
             'Width': 'slat period px', 'Feather': 'px soft edge'},
     notes="Use ROUND(MODULO(i + 0.5, w) - 0.5) for integer pixel indices (compositor GPU modulo quirk).",
     custom_hint="fx.register('venetian_blinds', 'comp', [...], builder)."))
A(_e('ae', 'Transition', 'Block Dissolve', 'native',
     _WIPE_COMP + " Coverage: r = ShaderNodeTexWhiteNoise(floor(p / block)) per block; visible where r > c; Feather = blur "
     "of the mask (blur.gaussian).", 'fx.register (comp wrapper)', aliases=['块溶解'], nodes=_WIPE_NODES + ('ShaderNodeTexWhiteNoise',),
     fidelity='~92%', params={'Block Width / Height': 'block px', 'Feather': 'mask blur sigma', 'Soft Edges': 'feather on',
                              'Transition Completion': 'c'},
     notes="Random order differs from AE (different hash): pattern-level match."))
A(_e('ae', 'Transition', 'Gradient Wipe', 'native',
     _WIPE_COMP + " Coverage from a gradient layer's luma L: v = clamp((L - c (1 + s) + s) / s) (s = softness), inverted "
     "with Invert Gradient.", 'fx.register (comp wrapper) with ctx.image(map)', aliases=['渐变擦除', 'CC Image Wipe', 'CC 图像擦除'],
     nodes=_WIPE_NODES, fidelity='~96%',
     params={'Transition Completion': 'c', 'Transition Softness': 's = percent / 100', 'Gradient Layer': 'map image (core.data_image)',
             'Gradient Placement': 'stretch / tile the map', 'Invert Gradient': 'L -> 1 - L'}))
A(_e('ae', 'Transition', 'Iris Wipe', 'kit',
     "A star / polygon path as track matte, scaled about the iris centre.",
     'shape.path_layer (star polygon) + anim.key_scale + core.matte(L, iris, mode="alpha_inverted")', aliases=['光圈擦除'],
     fidelity='~95%', params={'Iris Points': 'polygon / star vertices', 'Outer / Inner Radius': 'star radii',
                              'Use Inner Radius': 'star vs polygon', 'Feather': 'fx.blur on the matte layer',
                              'Rotation': 'anim.key_rotation'}))
A(_e('ae', 'Transition', 'Card Wipe', 'custom', "3D flipping cards.", None, aliases=['卡片擦除'], priority=3, fidelity='~80%',
     custom_hint="Grid of image_layers (one per card) cropped from the layer, flip via anim.key_scale x through 0 with a "
                 "swap to the back image at the midpoint; staggered (anim.stagger)."))
A(_e('ae', 'Transition', 'CC Grid Wipe', 'kit', "Cells revealed in order: mask.bars_layer + keyed window, or per-cell rects.",
     'mask.bars_layer; Mask.key_window', aliases=['CC 网格擦除'], priority=3, fidelity='~88%'))
A(_e('ae', 'Transition', 'CC Radial ScaleWipe', 'kit', "Expanding circle matte (mask.ellipse keyed W/H).",
     'mask.add_mask(L, "ellipse") + Mask.key', aliases=['CC 径向缩放擦除', 'CC Light Wipe', 'CC 光线擦除'], priority=3,
     fidelity='~88%'))
A(_e('ae', 'Transition', 'CC Jaws', 'custom', "Zig-zag split halves sliding apart.", 'core.poly_layer mattes + core.key_position',
     aliases=['CC 锯齿'], priority=3, fidelity='~88%', custom_hint="Two zig-zag polygons as mattes of two copies, slide apart."))
A(_e('ae', 'Transition', 'CC Twister', 'custom', "Twisting 3D strip.", None, aliases=['CC 扭曲'], priority=3, fidelity='~70%',
     custom_hint="Row-wise horizontal scale = cos(twist(y)) with a back-face swap: bake effect."))

# ---------------------------------------------------------------- Layer features
A(_e('ae', 'Layer', 'Blending Modes', 'kit',
     "The 16 W3C modes are built as compositor Mix nodes / node groups on code values (core).",
     "blend='multiply' | 'screen' | 'overlay' | 'darken' | 'lighten' | 'color-dodge' | 'color-burn' | 'hard-light' | "
     "'soft-light' | 'difference' | 'exclusion' | 'hue' | 'saturation' | 'color' | 'luminosity' (core.norm_blend)",
     aliases=['混合模式', 'Blend Mode', 'Transfer Mode'], nodes=['ShaderNodeMix'], priority=1, fidelity='~98%',
     params={'Normal / Multiply / Screen / Overlay / Darken / Lighten / Difference / Exclusion': 'same name',
             'Color Dodge / Color Burn / Hard Light / Soft Light / Hue / Saturation / Color / Luminosity':
                 "same name (AE 'Classic Color Dodge/Burn' differ slightly)",
             'Add / Linear Dodge': "blend='add' (aliases 'linear-dodge', 'plus-lighter')",
             'Linear Burn / Vivid Light / Linear Light / Pin Light / Hard Mix / Subtract / Divide / Darker Color / '
             'Lighter Color / Dissolve / Silhouette / Stencil': 'not in the kit (custom); Stencil / Silhouette = core.matte '
                                                               'on everything below'},
     notes="AE Soft Light is close to, not identical with, W3C soft-light; Hue/Saturation/Color/Luminosity use the same "
           "Lum weights (.3, .59, .11) family. 8/16 bpc AE blends on code values like the kit."))
A(_e('ae', 'Layer', 'Add (Linear Dodge) blend', 'kit',
     "A Mix node blend 'ADD' (clamped at 1) in the layer's compositor blend step: min(1, backdrop + source), mixed by the "
     "source alpha.", "blend='add' on any layer or group (aliases 'linear-dodge', 'plus-lighter')",
     aliases=['相加', '线性减淡', 'Linear Dodge', 'Plus Lighter'], nodes=['ShaderNodeMix'], priority=1, fidelity='~98%',
     params={'Mode Add': "blend='add'", 'Opacity': 'opacity= (or key_opacity); the add is mixed by alpha'},
     notes="Very common in MG (glows, light leaks, particles). tests/blend_modes: max err 0.64 code values vs numpy "
           "min(1, b + s). Linear Burn / Subtract are still custom."))
A(_e('ae', 'Layer', 'Track Matte', 'kit', "The source layer's alpha / luma multiplies the target (core).",
     'core.matte(target, source, mode="alpha" | "alpha_inverted" | "luma" | "luma_inverted")', aliases=['轨道遮罩', 'Track Matte (Alpha / Luma)'],
     priority=1, fidelity='~99%',
     params={'Alpha Matte': 'mode="alpha"', 'Alpha Inverted Matte': 'mode="alpha_inverted"', 'Luma Matte': 'mode="luma"',
             'Luma Inverted Matte': 'mode="luma_inverted"', 'matte layer visibility (eye off)': 'show_source=False (default)'},
     notes="Luma = Rec.709 of the premultiplied colour over black (AE uses the same for 8/16 bpc as far as known)."))
A(_e('ae', 'Layer', 'Adjustment Layer', 'kit',
     "A group of everything below (same parent) with the effect stack on the group.",
     'comp.adjustment_layer(name, z, effects=[...], blur=, opacity=) (pending)', aliases=['调整图层'], priority=1, pending=True,
     fidelity='~98%',
     params={'effects': 'the AE effects in order -> fx list', 'Opacity': 'opacity= (mix adjusted vs not, AE meaning)',
             'Mask on the adjustment layer': 'mask the group result (mask.add_mask on a copy / core.matte)'}))
A(_e('ae', 'Layer', 'Precompose', 'kit',
     "Group = composite then treat as one layer. With its own time: comp.precomp.",
     'core.group(name, layers) (no own timeline); comp.precomp(name, build, rect, frames, offset=, speed=, loop=) (pending)',
     aliases=['预合成', 'Precomp', 'Pre-compose'], priority=1, pending=True, fidelity='~99%',
     params={'Collapse Transformations': 'core.group keeps layers live (similar); precomp renders a sub-scene',
             'Time stretch / start offset': 'precomp speed= / offset= / start='}))
A(_e('ae', 'Layer', 'Time Remapping', 'kit', "Precomp frame index as a function of time.",
     'comp.precomp(..., speed=, offset=) for linear; per-frame table via comp.precomp(frames=) + sequence (pending)',
     aliases=['时间重映射', 'Time Remap', 'Time Stretch', '时间伸缩', 'Time-Reverse Layer', '时间反向图层'], pending=True,
     fidelity='~95%',
     params={'Time Remap keys': 'linear segments -> speed/offset; curved -> pre-render the precomp as a sequence and '
                                'drive sequence.sequence_layer with a {scene_frame: source_frame} map'},
     custom_hint="Non-linear remap: render the precomp once (frames), then sequence_layer with numbers mapped per frame."))
A(_e('ae', 'Layer', 'Motion Blur', 'native',
     "Scene motion blur: scene.render.use_motion_blur = True, scene.render.motion_blur_shutter = Shutter Angle / 360, "
     "scene.render.motion_blur_position 'CENTER' when Shutter Phase = -Angle/2, scene.eevee.motion_blur_steps from "
     "Samples Per Frame.", None, aliases=['运动模糊', 'Motion Blur switch'], nodes=[], priority=1, fidelity='~88%',
     params={'Shutter Angle': 'motion_blur_shutter = angle / 360 (180 -> 0.5)',
             'Shutter Phase': "-angle/2 -> 'CENTER'; 0 -> 'START'",
             'Samples Per Frame / Adaptive Sample Limit': 'scene.eevee.motion_blur_steps (and Eevee samples)'},
     notes="NOT yet tested with the kit's view-layer / compositor passes; object (transform) motion only. Shader-side "
           "motion (keyed masks, offsets inside materials) is not blurred: use CompositorNodeVecBlur or frame averaging.",
     custom_hint="If Eevee blur does not reach the passes: render sub-frames (scene.render.fps_base trick or "
                 "frame_set(f, subframe=)) and average in numpy (bake)."))
A(_e('ae', 'Layer', '3D Camera parallax', 'kit',
     "Multiplane: one 2D transform per layer from a virtual camera (no true perspective).",
     'anim.parallax([(layer, factor), ...], camera_keys=[(frame, pan_x, pan_y, zoom, curve)])',
     aliases=['3D 摄像机', 'Camera', '摄像机', 'Parallax', '视差'], priority=1, fidelity='~95%',
     params={'layer Z position': 'factor f = zoom / (zoom + z) relative to the focus plane (z = 0 -> f = 1; far layers f < 1)',
             'Camera position (pan)': 'pan_x, pan_y px', 'Camera Zoom / dolly': 'zoom ratio (Z)',
             'Depth of Field': 'per-layer fx.blur with sigma growing with |z - focus| (blur.face_referenced_sigma)'},
     notes="Exact for camera moves parallel to the layers. Use layer3d.scene_layer for perspective, real depth of field and camera_dolly_zoom, or gltf.gltf_layer for an imported scene."))
A(_e('ae', 'Layer', 'Easy Ease', 'kit', "CSS cubic-bezier on the F-curve handles (exact solve).",
     "anim.ease(..., curve=(0.3333, 0, 0.6667, 1)); curve= on core.key_position / core.key_opacity / anim.key_scale", aliases=['缓动', 'F9', 'Easy Ease In', 'Easy Ease Out'],
     priority=1, fidelity='~99%',
     params={'Easy Ease (both)': 'curve=(0.3333, 0, 0.6667, 1)', 'Easy Ease In (Shift+F9)': 'curve on the segment INTO the key: (0, 0, 0.6667, 1) on the previous key',
             'Easy Ease Out (Ctrl+Shift+F9)': 'curve=(0.3333, 0, 1, 1)',
             'Graph Editor speed / influence': 'x1 = influence_out / 100, y1 = speed_out * x1 * dt / dv; x2 = 1 - influence_in / 100, '
                                               'y2 = 1 - speed_in * (1 - x2) * dt / dv (dt frames, dv value change)'},
     notes="Exact for 1D properties. AE spatial position paths with roving / curved motion paths: also key the path shape."))
A(_e('ae', 'Layer', 'Parenting', 'native', "Object parenting (obj.parent) or Constraint CHILD_OF; groups move together via core.group.",
     'anim.rig(layer, anchor)', aliases=['父级', 'Parent', 'Null Object', '空对象'], nodes=['Constraint:CHILD_OF'], fidelity='~97%',
     notes="Kit layers are planes in pixel space: parent to the rig empty of the parent layer."))
A(_e('ae', 'Layer', 'Masks', 'kit', "Shader masks on the layer alpha.",
     'mask.add_mask(L, kind="rect" | "ellipse" | "polygon" | "gradient", mode=, feather=, invert=)', aliases=['蒙版', 'Mask'],
     priority=1, fidelity='~97%',
     params={'Mask Path': 'polygon points px (static) / rect / ellipse', 'Mask Feather': 'feather= px',
             'Mask Opacity': 'opacity=', 'Mask Expansion': 'fx.morphology on a matte layer (pending) or offset the polygon',
             'Mode Add / Subtract / Intersect / Difference': "mode='add' / 'subtract' / 'intersect' / 'exclude'",
             'Inverted': 'invert=True', 'Mask Path animation': 'custom: see custom_hint'},
     notes="Rect / ellipse params are keyable (Mask.key); polygon shape is baked once (static).",
     custom_hint="Animated free-form mask: shape.path_layer per keyed shape as a matte, or bake a coverage sequence and "
                 "use sequence.sequence_alpha_layer as the matte source."))
A(_e('ae', 'Layer', 'Auto-Orient', 'native', "Constraint FOLLOW_PATH with use_curve_follow, or anim.follow_path(orient=True).",
     'anim.follow_path(layer, d, frames, orient=True) (pending)', aliases=['自动定向', 'Orient Along Path'],
     nodes=['Constraint:FOLLOW_PATH'], priority=3, pending=True, fidelity='~95%'))
A(_e('ae', 'Layer', 'Outer Glow (Layer Style)', 'kit', "Coloured blurred alpha under the layer.",
     'fx.glow(blur, color, strength)', aliases=['外发光'], fidelity='~93%',
     params={'Size': 'blur sigma = Size * k (PS/AE size ~ 2-3 sigma)', 'Spread': 'fx.morphology dilate before blur (pending)',
             'Opacity / Color': 'color alpha', 'Blend Mode': "kit glow is 'normal' under the layer; Screen -> close for dark bgs"}))
A(_e('ae', 'Layer', 'Inner Shadow (Layer Style)', 'custom', "Inverted alpha, blurred, offset, kept inside the alpha.",
     'fx.register (comp wrapper)', aliases=['内阴影', 'Inner Glow', '内发光'], nodes=['CompositorNodeBlur', 'CompositorNodeTranslate'],
     fidelity='~92%',
     custom_hint="Comp builder: a = 1 - alpha -> blur.gaussian -> CompositorNodeTranslate -> times original alpha -> colour "
                 "-> mix over the layer colour."))
A(_e('ae', 'Layer', 'Stroke (Layer Style)', 'kit', "Dilated alpha minus alpha, filled with the colour, under / over the layer.",
     'fx.morphology(radius, "dilate") on a filled copy (pending)', aliases=['描边（图层样式）', 'Outline'],
     nodes=['CompositorNodeDilateErode'], pending=True, fidelity='~93%',
     params={'Size': 'radius px', 'Position Outside / Inside / Center': 'dilate / erode / both half'}))
A(_e('ae', 'Layer', 'Color Overlay (Layer Style)', 'kit', "= Fill effect.", 'fx.color_matrix(matrix)', aliases=['颜色叠加'],
     priority=3, fidelity='~99%'))
A(_e('ae', 'Layer', 'Gradient Overlay (Layer Style)', 'kit', "Gradient layer clipped to the layer.",
     'core.gradient_layer + core.matte(grad, layer)', aliases=['渐变叠加'], priority=3, fidelity='~97%'))

# ---------------------------------------------------------------- Shape-layer operators
A(_e('ae', 'Shape operators', 'Trim Paths', 'kit', "Stroke drawn between two arc-length fractions (exact coverage shader).",
     'shape.path_layer(..., trim=(s, e)); shape.key_trim(layer, start, end, frame, curve=)', aliases=['修剪路径', 'Trim Path'],
     priority=1, fidelity='~99%',
     params={'Start / End (%)': 'start = Start / 100, end = End / 100 (key both with the AE easing)',
             'Offset (deg)': 'shift both by Offset / 360 along the path; wrap-around (start > end across the path start) is '
                             'not supported: split into two keys ranges or rotate the path start point in d',
             'Trim Multiple Shapes': 'Simultaneously -> same trim on each path layer; Individually -> one path_layer with '
                                     'all subpaths concatenated (total length)'},
     notes="Ends take the layer linecap like AE's stroke cap."))
A(_e('ae', 'Shape operators', 'Repeater', 'kit',
     "N copies with a compounding transform; plain Python loop over layer calls.",
     'loop: shape.path_layer(...) + anim.key_position / key_scale / key_rotation per copy', aliases=['中继器'], priority=1,
     fidelity='~99%',
     params={'Copies': 'N', 'Offset': 'start index o (copy i uses i + o)',
             'Composite': 'Above -> copy i z = base + i * 0.001; Below -> base - i * 0.001',
             'Transform: Anchor Point': 'anchor= of every copy',
             'Transform: Position': 'copy i offset = (i + o) * P (applied in the rotated frame: compose T^i)',
             'Transform: Scale': 'copy i scale = S^(i+o) (per axis, as fractions)',
             'Transform: Rotation': 'copy i rotation = (i + o) * R deg (clockwise)',
             'Start / End Opacity': 'copy i opacity = lerp(Start, End, i / (N - 1)) / 100'},
     notes="Exact: AE Repeater is the matrix power T^i about the anchor; compute each copy's matrix in Python and set "
           "position / rotation / scale from it."))
A(_e('ae', 'Shape operators', 'Offset Paths', 'native',
     "Raster: CompositorNodeDilateErode Type 'Distance' on the rendered shape (round joins). Vector: GeometryNodeSDFGridOffset "
     "on a grid from the filled curve, or offset the path in Python.", 'fx.morphology(radius, operator) (pending)',
     aliases=['位移路径', 'Offset Path'], nodes=['CompositorNodeDilateErode', 'GeometryNodeSDFGridOffset'], pending=True,
     fidelity='~93%', params={'Amount': '> 0 dilate px, < 0 erode', 'Line Join': 'Round = distance (native); Miter / Bevel: vector '
                                                                                 'offset in Python', 'Copies / Copy Offset': 'loop'}))
A(_e('ae', 'Shape operators', 'Wiggle Paths', 'native',
     "Curve object + Geometry Nodes: GeometryNodeResampleCurve (Points ~ length / Size detail) -> GeometryNodeSetPosition "
     "Offset = (ShaderNodeTexNoise(position, W = time * speed) - 0.5) * 2 * Size -> GeometryNodeFillCurve -> registered "
     "as a layer (core.register_layer).", 'core.register_layer(obj, z)', aliases=['摆动路径', 'Wiggle Path'],
     nodes=['GeometryNodeResampleCurve', 'GeometryNodeSetPosition', 'ShaderNodeTexNoise', 'GeometryNodeFillCurve'],
     fidelity='~85%', params={'Size': 'offset amplitude px', 'Detail': 'segments per length', 'Points': 'Corner -> poly; Smooth -> '
                              'GeometryNodeCurveSetHandles auto', 'Wiggles/Second': 'W speed', 'Correlation': 'noise scale',
                              'Random Seed': 'W offset'},
     notes="Mesh edges are Eevee-sampled (not the kit's exact coverage); stroke needs GeometryNodeCurveToMesh with a profile.",
     custom_hint="Alternative inside the kit: displace the path points in Python per frame and show one baked path_layer per "
                 "frame with core.show (exact AA, more layers)."))
A(_e('ae', 'Shape operators', 'Round Corners', 'native', "GeometryNodeFilletCurve (Radius px, Bezier mode).",
     'or Python: rewrite the SVG path with arcs, then shape.path_layer', aliases=['圆角'], nodes=['GeometryNodeFilletCurve'],
     fidelity='~95%', params={'Radius': 'px'}))
A(_e('ae', 'Shape operators', 'Zig Zag', 'native',
     "GeometryNodeResampleCurve (Count = Ridges * 2 per segment) -> GeometryNodeSetPosition Offset = normal * Size * "
     "(index mod 2 ? +1 : -1) (GeometryNodeInputIndex, GeometryNodeInputNormal, ShaderNodeMath) -> Smooth points: "
     "GeometryNodeCurveSetHandles 'AUTO'.", 'core.register_layer', aliases=['锯齿', 'ZigZag'],
     nodes=['GeometryNodeResampleCurve', 'GeometryNodeSetPosition', 'GeometryNodeInputIndex', 'GeometryNodeInputNormal',
            'ShaderNodeMath', 'GeometryNodeCurveSetHandles'], fidelity='~92%',
     params={'Size': 'px', 'Ridges per segment': 'resample count', 'Points': 'Corner / Smooth'},
     custom_hint="Or compute the zig-zag polyline in Python and draw with shape.path_layer (exact AA)."))
A(_e('ae', 'Shape operators', 'Pucker & Bloat', 'native', "GN SetPosition: move vertices toward / away from the centroid, handles opposite.",
     'core.register_layer', aliases=['收缩和膨胀'], nodes=['GeometryNodeSetPosition', 'GeometryNodeCurveSetHandles'], priority=3,
     fidelity='~85%'))
A(_e('ae', 'Shape operators', 'Twist', 'native', "GN SetPosition rotating each point by Angle * distance from Center.",
     'core.register_layer', aliases=['扭转'], nodes=['GeometryNodeSetPosition', 'ShaderNodeVectorRotate'], priority=3,
     fidelity='~85%'))
A(_e('ae', 'Shape operators', 'Merge Paths', 'kit',
     "Add / Exclude = concatenated subpaths with fill_rule; Subtract / Intersect = masks between two path layers.",
     'shape.path_layer(d=d1 + " " + d2, fill_rule="nonzero" | "evenodd"); core.matte(a, b, "alpha" | "alpha_inverted")',
     aliases=['合并路径'], nodes=['GeometryNodeMeshBoolean'], fidelity='~97%',
     params={'Mode': "Merge / Add -> nonzero concatenation; Exclude Intersections -> evenodd; Subtract -> core.matte "
                     "alpha_inverted; Intersect -> core.matte alpha"}))
A(_e('ae', 'Shape operators', 'Stroke Dashes', 'kit', "SVG stroke-dasharray on the path layer.",
     'shape.path_layer(..., dasharray=[dash, gap, ...], dashoffset=); shape.key_dash_offset (pending)', aliases=['虚线', 'Dashes'],
     pending=True, fidelity='~97%', params={'Dash / Gap': 'dasharray px', 'Offset': 'dashoffset px (keyable)'}))
A(_e('ae', 'Shape operators', 'Gradient Fill', 'kit', "SVG linear / radial gradient paint.",
     'shape.path_layer(fill=shape.linear(p1, p2, stops) | shape.radial(center, r, stops))', aliases=['渐变填充', 'Gradient Stroke', '渐变描边'],
     fidelity='~98%'))

# ---------------------------------------------------------------- Text animators
A(_e('ae', 'Text', 'Text Animator (per-character Position / Scale / Rotation / Opacity)', 'kit',
     "One layer per glyph at its laid-out position, each keyed with a delay.",
     'text.glyph_layers(name, text, ...) + text.key_glyphs(glyphs, fn, start, every, order) / anim.stagger (pending)',
     aliases=['文本动画制作工具', 'Animator', '动画制作工具', 'Per-character animation', '逐字动画'], priority=1, pending=True,
     fidelity='~95%',
     params={'Position': 'per glyph anim.key_position offset from its rest place', 'Scale': 'anim.key_scale about the glyph '
             'anchor (Anchor Point Grouping: Character)', 'Rotation': 'anim.key_rotation', 'Opacity': 'core.key_opacity',
             'Fill / Stroke Color': 'fx.color_matrix per glyph (keyed)', 'Tracking Amount': 'shift glyph i by i * t px',
             'Anchor Point Grouping': 'Character -> glyph boxes; Word / Line -> group glyphs (core.group) first'},
     notes="Glyph-level layers keep the font's look; kerning is not applied in per-glyph layouts (same as reveal)."))
A(_e('ae', 'Text', 'Range Selector', 'kit',
     "Amount per character from Start / End / Offset and Shape; turn it into per-glyph delays or values.",
     'text.key_glyphs(glyphs, fn, start, every, order) (pending); anim.stagger_frames(n, every, start, order, seed) (pending)',
     aliases=['范围选择器', 'Range Selector (Characters)'], priority=1, pending=True, fidelity='~96%',
     params={'Start / End / Offset (%)': "N units (characters / words / lines). Unit i covers [i, i+1); selection window "
                                         "[s, e] = [(Start + Offset) / 100 * N, (End + Offset) / 100 * N]",
             'Shape': "Square: amount_i = clamp(e - i) * clamp(i + 1 - s) (overlap fraction); Ramp Up: amount = clamp((i + .5 - s) / "
                      "(e - s)); Ramp Down: 1 - Ramp Up; Triangle: 1 - |2 t - 1|; Round: sqrt(1 - (2 t - 1)^2); Smooth: "
                      "smoothstep(t) with t = (i + .5 - s) / (e - s)",
             'Ease High / Ease Low': 'remap amount through a bezier (ease)', 'Mode': 'Add / Subtract / Intersect ... between selectors',
             'Based On': 'Characters / Characters Excluding Spaces / Words / Lines', 'Order Randomize / Random Seed': "order='random', seed",
             'Amount': 'scales every property value'},
     notes="A cascade (Offset keyed 0 -> 100 with Square shape) is exactly 'glyph i starts at start + i * every' with "
           "every = duration / N: use text.key_glyphs / anim.stagger. Formulas for Ramp / Triangle shapes are the common "
           "reading of AE, check one frame."))
A(_e('ae', 'Text', 'Typewriter', 'kit', "One layer, first n characters shown (keyed reveal).",
     'text.type_on(layer, start, chars_per_frame); text.set_reveal(layer, {frame: n})', aliases=['打字机', 'Type on', '打字效果'],
     priority=1, fidelity='~99%',
     params={'Range Selector Start keyed 0 -> 100 with Opacity 0 (Square)': 'chars_per_frame = N / duration_frames',
             'Cursor': 'a separate text / color layer keyed to the glyph box x (text.glyph_boxes)'},
     notes="No kerning in reveal layouts (as documented in text.md)."))
A(_e('ae', 'Text', 'Per-character Blur', 'kit', "Glyph layers each with a keyed fx.blur.",
     'text.glyph_layers + fx.blur per glyph + text.key_glyphs (pending)', aliases=['逐字模糊', 'Blur animator'],
     pending=True, fidelity='~95%'))
A(_e('ae', 'Text', 'Wiggly Selector', 'kit', "Per-glyph noise on the animated values.",
     'anim.wiggle(target, prop, amplitude, frequency, seed=i) per glyph (pending)', aliases=['摆动选择器'], pending=True,
     fidelity='~88%', notes="Noise basis differs; look match."))
A(_e('ae', 'Text', 'Source Text keyframes', 'kit', "A per-frame string table on one layer.", 'text.set_body(layer, {frame: "text"})',
     aliases=['源文本'], fidelity='~99%'))
A(_e('ae', 'Text', 'Character Offset (decoder / scramble)', 'kit',
     "Random-character strings per frame resolving into the final text.", 'text.set_body(layer, {frame: scrambled})',
     aliases=['字符位移', 'Decoder', '解码效果'], fidelity='~97%',
     custom_hint="Build the table in Python: character i shows random glyphs until frame start + i * every."))
A(_e('ae', 'Text', 'Text on a Path', 'kit', "Text laid along a curve.", 'text.text_layer(..., curve=points); text.arc_curve',
     aliases=['路径文本', 'Path Options', '路径选项'], fidelity='~95%',
     notes="Animated First Margin (text sliding along the path) needs per-frame layout: text.glyph_layers + anim.follow_path (pending)."))
A(_e('ae', 'Text', 'Tracking animation', 'kit', "Glyph layers moved apart: glyph i offset by i * tracking.",
     'text.glyph_layers + anim.key_position (pending)', aliases=['字符间距动画', 'Tracking'], pending=True, fidelity='~96%'))

# ---------------------------------------------------------------- Expressions
A(_e('ae', 'Expressions', 'wiggle(freq, amp)', 'native',
     "F-curve modifier NOISE on the property's F-curve(s): blend_type 'ADD', scale = fps / freq, strength = 2 * amp, "
     "depth = octaves - 1, phase = per-axis seed, offset.",
     'anim.wiggle(target, prop, amplitude, frequency, seed=, octaves=, amp_mult=) (pending)', aliases=['摆动', 'wiggle'],
     nodes=['FModifier:NOISE'], priority=1, pending=True, fidelity='~88%',
     params={'freq': 'scale = fps / freq (frames per noise period)', 'amp': 'strength = 2 * amp (Blender noise is about '
             '+-strength/2; check the max excursion once)', 'octaves': 'depth = octaves - 1', 'amp_mult': 'roughness',
             't (time)': 'not supported (noise runs on the frame)'},
     notes="Statistical match (same frequency and amplitude); the exact path differs. anim.wiggle may bake its own "
           "noise for an exact AE-like curve."))
A(_e('ae', 'Expressions', "loopOut('cycle')", 'native',
     "F-curve modifier CYCLES: mode_after 'REPEAT' (cycle), 'MIRROR' (pingpong), 'REPEAT_OFFSET' (offset); 'continue' = "
     "F-curve extrapolation 'LINEAR'.", "anim.loop(target, prop, mode='repeat' | 'pingpong' | 'offset') (pending)",
     aliases=['循环', 'loopOut', "loopOut('pingpong')", "loopOut('offset')"], nodes=['FModifier:CYCLES'], priority=1,
     pending=True, fidelity='~99%',
     params={'type': "cycle -> REPEAT; pingpong -> MIRROR; offset -> REPEAT_OFFSET; continue -> fcurve.extrapolation = 'LINEAR'",
             'numKeyframes': 'restrict the cycle range: use_restricted_range / frame_start on the modifier, or key only '
                             'the last n keys in a separate F-curve'},
     notes="Exact for keyed values."))
A(_e('ae', 'Expressions', "loopIn('cycle')", 'native', "F-curve modifier CYCLES mode_before (same values as loopOut).",
     "anim.loop (pending)", aliases=['loopIn'], nodes=['FModifier:CYCLES'], pending=True, fidelity='~99%'))
A(_e('ae', 'Expressions', 'valueAtTime(time - delay)', 'kit',
     "Bake f(t - d) per frame, or copy and shift the keys.", 'easing.key(target, prop, frames, fn)',
     aliases=['延时', 'delay', 'valueAtTime'], fidelity='~99%',
     params={'delay': 'd frames = seconds * fps; fn(f) = value of the leader at f - d',
             'index-based cascades': 'anim.stagger (pending)'}))
A(_e('ae', 'Expressions', 'linear() / ease()', 'kit', "Remotion-style interpolate baked per frame.",
     'easing.key_interpolate(target, prop, frame_range, input_range, output_range, easing=)', aliases=['linear', 'ease', 'easeIn',
     'easeOut', '插值表达式'], fidelity='~97%',
     params={'linear(t, tMin, tMax, v1, v2)': 'input_range=(tMin, tMax) frames, output_range=(v1, v2), extrapolate clamp',
             'ease / easeIn / easeOut': "easing=Easing.bezier(.33, 0, .67, 1) family (AE's exact ease() curve unknown)"}))
A(_e('ae', 'Expressions', 'time * n', 'native', "Linear F-curve with extrapolation 'LINEAR', or F-curve modifier GENERATOR (poly order 1).",
     None, aliases=['time*', '匀速旋转'], nodes=['FModifier:GENERATOR'], priority=3, fidelity='~99%'))
A(_e('ae', 'Expressions', 'Math.sin oscillation', 'native',
     "F-curve modifier FNGENERATOR function_type 'SIN': amplitude, phase_multiplier = 2 pi f / fps, phase_offset, value_offset.",
     None, aliases=['正弦', 'sin'], nodes=['FModifier:FNGENERATOR'], priority=3, fidelity='~99%'))
A(_e('ae', 'Expressions', 'Inertial bounce / overshoot', 'kit',
     "Bake the exact expression formula per frame: v + amp * sin(freq * t * 2 pi) / exp(decay * t) after the last key.",
     'easing.key(target, prop, frames, fn); easing.key_spring for a spring look', aliases=['弹性', 'bounce', 'overshoot', '惯性回弹'],
     fidelity='~99%', params={'amp / freq / decay': 'copy the expression constants into fn (t in seconds = frames / fps)'}))
A(_e('ae', 'Expressions', 'posterizeTime(fps)', 'native', "F-curve modifier STEPPED frame_step = scene fps / fps.", None,
     aliases=['posterizeTime'], nodes=['FModifier:STEPPED'], fidelity='~99%'))
A(_e('ae', 'Expressions', 'random() / seedRandom()', 'kit', "Python random values baked as keys.", 'core.key_table',
     aliases=['random', 'seedRandom', '随机'], priority=3, fidelity='~97%', notes="Values differ from AE's generator; distribution matches."))
A(_e('ae', 'Expressions', 'smooth()', 'native', "F-curve modifier SMOOTH (sigma, filter_width).", None, aliases=['smooth'],
     nodes=['FModifier:SMOOTH'], priority=3, fidelity='~92%'))

# ============================================================================================================ Fusion
A(_e('fusion', 'Nodes', 'Blur', 'kit', "Calibrated CompositorNodeBlur (Gaussian).", 'fx.blur(sigma)', aliases=['模糊', 'Blur (Fusion)'],
     nodes=['CompositorNodeBlur'], priority=1, fidelity='~96%',
     params={'Filter': "Gaussian -> fx.blur; Box -> CompositorNodeBlur 'Flat'; Fast Gaussian -> fx.blur; Multi-box -> fx.blur",
             'Blur Size (X / Y)': 'sigma = Blur Size * k (Fusion size is in pixels-ish; unmeasured). ' + _MEASURE_SIGMA,
             'Lock X/Y': 'fx.blur((sx, sy)) when unlocked', 'Blend': 'mix with the input (fx.soft(sigma, blend))',
             'Clipping Mode': 'Frame -> kit default; Domain / None: n/a'}))
A(_e('fusion', 'Nodes', 'Glow', 'native', _GLOW_RECIPE, 'fx.register (comp wrapper) with blur.gaussian', aliases=['辉光', '发光'],
     nodes=_GLOW_NODES, priority=1, fidelity='~92%',
     params={'Filter': 'Gaussian / Box (Flat)', 'Glow Size': 'sigma = Size * k (measure)', 'Glow': 'intensity (add gain)',
             'Apply Mode': 'Normal (add) / Merge Under / Threshold', 'Threshold': 'luma threshold (Apply Mode Threshold)',
             'High-Low Threshold (Color Scale)': 'two-sided Math clamp + per-channel gain', 'Blend': 'mix'}))
A(_e('fusion', 'Nodes', 'Soft Glow', 'native', "Same as Glow but the glow is screened (ShaderNodeMix SCREEN), threshold on luma.",
     'fx.register (comp wrapper)', aliases=['柔光辉光', 'SoftGlow'], nodes=_GLOW_NODES, fidelity='~90%'))
A(_e('fusion', 'Nodes', 'Transform', 'kit', "Object transforms with an anchor (pivot).",
     'anim.key_position(L, x, y, f, anchor=), anim.key_scale, anim.key_rotation', aliases=['变换', 'Xf'], priority=1,
     fidelity='~99%',
     params={'Center': 'normalised, y up, origin bottom-left: x_px = cx * W, y_px = (1 - cy) * H',
             'Pivot': 'anchor = (px * W, (1 - py) * H)', 'Size / Aspect': 'sx = Size * Aspect, sy = Size (check Aspect side)',
             'Angle': 'Fusion CCW positive -> kit clockwise: degrees = -Angle', 'Flip Horizontal / Vertical': 'anim.key_scale(-1, 1) / (1, -1)',
             'Edges': 'Canvas (transparent) = default; Wrap -> CompositorNodeTransform Extension Repeat',
             'Motion Blur': 'Layer > Motion Blur'}))
A(_e('fusion', 'Nodes', 'Merge', 'kit', "Foreground over background: z order + blend + opacity.",
     "z order; blend= (16 W3C modes); opacity=", aliases=['合并', 'Merge (Fusion)'], priority=1, fidelity='~96%',
     params={'Apply Mode': 'Normal / Screen / Multiply / Overlay / Soft Light / Hard Light / Color Dodge / Color Burn / '
                           'Darken / Lighten / Difference / Exclusion / Hue / Saturation / Color / Luminosity -> same blend name',
             'Operator': 'Over (default); In -> core.matte(fg, bg, "alpha"); Held Out -> "alpha_inverted"; Atop -> '
                         'comp.clip_to_below (pending); XOr -> custom',
             'Subtractive - Additive slider': '1 = normal over; 0 = additive -> no kit add blend (see AE Layer > Add)',
             'Alpha Gain': '0 -> additive', 'Blend': 'opacity', 'Center / Size / Angle': 'transform of the foreground (Transform row)'}))
A(_e('fusion', 'Nodes', 'Background', 'kit', "Solid or gradient fill.", 'core.color_layer / core.gradient_layer / shape.radial_gradient_layer',
     aliases=['背景'], fidelity='~99%',
     params={'Type': 'Solid -> color_layer; Horizontal / Vertical / Four Corner / Gradient -> gradient_layer or radial'}))
A(_e('fusion', 'Nodes', 'Text+', 'kit', "Editable text layer; Follower = per-character animation.",
     'text.text_layer(...); per character: text.glyph_layers + text.key_glyphs (pending)', aliases=['文本+', 'Text Plus', 'TextPlus', 'Follower', '跟随器'],
     priority=1, pending=True, fidelity='~95%',
     params={'Font / Style / Size': 'font=, weight=, size_px = Size * H (Fusion Size is relative to frame height; check)',
             'Tracking / Line Spacing': 'tracking=, line_height=', 'Center': 'x, y px from normalised (y up)',
             'Write On (Start / End)': 'text.type_on / set_reveal', 'Shading elements (outline, shadow)': 'fx.drop_shadow / '
             'fx.morphology (pending) / fx.glow', 'Follower Delay / Order': 'text.key_glyphs(every=, order=)'}))
A(_e('fusion', 'Nodes', 'Color Corrector', 'native', "CompositorNodeColorCorrection (master / shadows / midtones / highlights).",
     None, aliases=['色彩校正器', 'ColorCorrector'], nodes=['CompositorNodeColorCorrection'], fidelity='~88%',
     params={'Master / Shadows / Midtones / Highlights: Contrast / Gain / Lift / Gamma / Saturation': 'matching ColorCorrection '
             'sockets (Lift -> Offset)', 'Ranges': 'Midtones Start / End'}))
A(_e('fusion', 'Nodes', 'Brightness Contrast', 'kit', "Gain, lift, gamma, contrast, brightness, saturation per channel.",
     'fx.levels / fx.component_transfer / fx.contrast / fx.saturate', aliases=['亮度对比度', 'BrightnessContrast', 'BC'], fidelity='~93%',
     params={'Gain': 'multiply (color_matrix diag)', 'Lift': 'raise blacks: out = lift + c (1 - lift)', 'Gamma': "('gamma', 1, 1/g, 0)",
             'Contrast': 'fx.contrast(1 + C)', 'Brightness': 'offset', 'Saturation': 'fx.saturate'}))
A(_e('fusion', 'Nodes', 'Hue Curves', 'native', "CompositorNodeHueCorrect (hue-indexed curves).", None, aliases=['色相曲线', 'HueCurves'],
     nodes=['CompositorNodeHueCorrect'], fidelity='~92%'))
A(_e('fusion', 'Nodes', 'Channel Booleans', 'kit', "Copy / combine channels: a colour matrix, or SeparateColor + Math + CombineColor.",
     'fx.color_matrix(matrix)', aliases=['通道布尔', 'ChannelBooleans'], nodes=['CompositorNodeSeparateColor', 'ShaderNodeMath',
                                                                               'CompositorNodeCombineColor'], fidelity='~98%'))
A(_e('fusion', 'Nodes', 'Displace', 'kit', "Map-driven displacement.", 'fx.displace(map, scale_x, scale_y, channel_x, channel_y)',
     aliases=['置换'], nodes=['CompositorNodeDisplace'], fidelity='~92%',
     params={'Type': 'XY -> fx.displace; Radial -> MapUV recipe', 'X / Y Channel': 'channel_x / channel_y',
             'X / Y Refraction': 'scale px = Refraction * W (normalised units; check)', 'Light Power (Refraction)': 'not supported'}))
A(_e('fusion', 'Nodes', 'Fast Noise', 'native', "ShaderNodeTexNoise (see AE Fractal Noise).", 'core.shader_layer',
     aliases=['快速噪波', 'FastNoise'], nodes=('ShaderNodeTexNoise', 'ShaderNodeMapRange', 'ShaderNodeVectorMath'), priority=1,
     fidelity='~85%',
     params={'Detail': 'Detail', 'Contrast / Brightness': 'MapRange', 'Lock X/Y / Scale': 'Scale = 1 / (Scale * base px)',
             'Angle': 'rotate coordinates', 'Seethe / Seethe Rate': 'W (4D) keyed = rate * frame',
             'Discontinuous / Inverted': 'abs / invert via Math', 'Type': 'Linear / Radial (gradient colour ramp)',
             'Color (Gradient)': 'ShaderNodeValToRGB'}))
A(_e('fusion', 'Nodes', 'Rays', 'native', "CompositorNodeGlare 'Sun Beams' (Sun Position, Size).", 'fx.register (comp wrapper)',
     aliases=['光线'], nodes=['CompositorNodeGlare'], fidelity='~85%',
     params={'Center': 'Sun Position (normalised)', 'Decay / Weight / Exposure': 'Size / Strength (look)', 'Threshold': 'Threshold'}))
A(_e('fusion', 'Nodes', 'Highlight', 'native', "CompositorNodeGlare 'Streaks' (Streaks count, Streaks Angle, Fade) or 'Simple Star'.",
     'fx.register (comp wrapper)', aliases=['高光'], nodes=['CompositorNodeGlare'], priority=3, fidelity='~82%'))
A(_e('fusion', 'Nodes', 'Shadow', 'kit', "Offset, softened alpha shadow.", 'fx.drop_shadow(dx, dy, blur, color)', aliases=['阴影'],
     fidelity='~93%', params={'Shadow Offset': 'normalised -> px (y up -> negate)', 'Softness': 'blur sigma (measure)',
                              'Shadow Color / Alpha': 'color', 'Light Distance / Z Map': 'not supported'}))
A(_e('fusion', 'Masks', 'Polygon', 'kit', "Polygon mask on the layer alpha (static shape).",
     'mask.add_mask(L, "polygon", points=[...], feather=, mode=, invert=)', aliases=['多边形遮罩', 'Polygon Mask', 'PolygonMask'],
     priority=1, fidelity='~97%',
     params={'Points': 'normalised (y up) -> px (x * W, (1 - y) * H); Bezier handles -> flatten in Python or shape.path_layer '
                       'as matte', 'Soft Edge': 'feather px = Soft Edge * W (normalised; check)', 'Border Width': 'dilate / erode: '
                       'fx.morphology on a matte (pending)', 'Invert': 'invert=True', 'Paint Mode': 'mode=',
             'Animated shape': 'custom (see AE Masks)'}))
A(_e('fusion', 'Masks', 'BSpline', 'kit', "Uniform cubic B-spline -> Bezier conversion, then a path matte.",
     'shape.path_layer(d) + core.matte', aliases=['B样条遮罩', 'BSpline Mask'], fidelity='~96%',
     custom_hint="B-spline control points P0..P3 -> Bezier: B0 = (P0 + 4P1 + P2)/6, B1 = (2P1 + P2)/3, B2 = (P1 + 2P2)/3, "
                 "B3 = (P1 + 4P2 + P3)/6."))
A(_e('fusion', 'Masks', 'Ellipse / Rectangle mask', 'kit', "Keyable ellipse / rect masks with feather and corner radius.",
     'mask.add_mask(L, "ellipse" | "rect", rect=, feather=, radius=)', aliases=['椭圆遮罩', '矩形遮罩', 'Ellipse Mask', 'Rectangle Mask'],
     fidelity='~98%'))
A(_e('fusion', 'Nodes', 'Duplicate', 'kit', "N copies with compounding transform (= AE Repeater).",
     'loop of layer calls + anim.key_position / anim.key_scale / anim.key_rotation per copy', aliases=['复制'], fidelity='~98%',
     params={'Copies': 'N', 'Time Offset': 'per-copy precomp offset (comp.precomp, pending)', 'Center / Size / Angle': 'T^i',
             'Gain / Blend': 'per-copy opacity'}))
A(_e('fusion', 'Particles', 'pEmitter', 'kit', "2D particle model baked per frame.", 'particles.emitter_layer(...)',
     aliases=['粒子发射器', 'pEmitter + pRender'], pending=True, fidelity='~85%',
     params={'Number / Number Variance': 'rate / rate jitter', 'Lifespan': 'life', 'Velocity / Angle': 'speed / direction',
             'Region': "emitter=('point' | 'line' | 'rect' | 'circle' | 'path', ...)", 'Style': "shape= ('circle', 'streak', 'sprite')",
             'pDirectionalForce (gravity)': 'gravity', 'pFriction': 'drag'}))
A(_e('fusion', 'Nodes', 'Corner Positioner', 'native', "CompositorNodeCornerPin (see AE Corner Pin).", 'fx.register (comp wrapper)',
     aliases=['边角定位器', 'CornerPositioner'], nodes=['CompositorNodeCornerPin'], fidelity='~96%'))
A(_e('fusion', 'Nodes', 'Lens Distort', 'native', "CompositorNodeLensdist (Radial; Fit).", 'fx.register (comp wrapper)',
     aliases=['镜头畸变', 'LensDistort'], nodes=['CompositorNodeLensdist'], fidelity='~85%'))
A(_e('fusion', 'Nodes', 'Film Grain', 'native', _GRAIN_RECIPE, 'core.shader_layer', aliases=['胶片颗粒', 'FilmGrain'],
     nodes=_GRAIN_NODES, fidelity='~85%',
     params={'Size': 'cell px', 'Strength': 'opacity', 'Softness': 'blur sigma', 'Monochrome / Seed / Lock Seed': 'one noise / W'}))
A(_e('fusion', 'Nodes', 'Directional Blur', 'native', _DBLUR_LINEAR + " Zoom / Radial / Centered types -> Scale / Rotation.",
     'fx.register (comp wrapper)', aliases=['方向模糊', 'DirectionalBlur'], nodes=['CompositorNodeDBlur', 'CompositorNodeTranslate'],
     fidelity='~90%', params={'Type': 'Linear / Centered (symmetric) -> Amount + Translate; Zoom -> Scale; Radial -> Rotation',
                              'Length': 'L normalised -> L * W px (check)', 'Angle': 'CCW deg -> a'}))
A(_e('fusion', 'Nodes', 'Defocus', 'native', "CompositorNodeBokehBlur with CompositorNodeBokehImage.", None, aliases=['散焦'],
     nodes=['CompositorNodeBokehBlur', 'CompositorNodeBokehImage'], priority=3, fidelity='~85%'))
A(_e('fusion', 'Modifiers', 'Shake', 'native', "F-curve modifier NOISE on position / rotation (see wiggle).", 'anim.wiggle (pending)',
     aliases=['抖动', 'Shake modifier'], nodes=['FModifier:NOISE'], pending=True, fidelity='~88%'))
A(_e('fusion', 'Modifiers', 'XY Path', 'native', "Constraint FOLLOW_PATH on a curve, or anim.follow_path.",
     'anim.follow_path(layer, d, frames, orient=) (pending)', aliases=['路径', 'Path modifier'], nodes=['Constraint:FOLLOW_PATH'],
     priority=3, pending=True, fidelity='~95%'))
A(_e('fusion', 'Nodes', 'Vortex', 'native', _MAPUV + " (twirl formula).", None, aliases=['漩涡'], nodes=_MAPUV_NODES, priority=3,
     fidelity='~85%'))
A(_e('fusion', 'Nodes', 'Letterbox', 'kit', "Bars outside the picture area.", 'core.new_scene(..., letterbox=)', aliases=['遮幅'],
     priority=3, fidelity='~99%'))
A(_e('fusion', 'Nodes', 'Crop', 'native', "CompositorNodeCrop, or simply the layer rect / mask.rect.", 'mask.add_mask(L, "rect")',
     aliases=['裁切'], nodes=['CompositorNodeCrop'], priority=3, fidelity='~99%'))
A(_e('fusion', 'Nodes', 'Luma Keyer', 'native', "CompositorNodeLumaMatte.", 'core.matte(mode="luma")', aliases=['亮度键', 'LumaKeyer'],
     nodes=['CompositorNodeLumaMatte'], priority=3, fidelity='~90%'))
A(_e('fusion', 'Nodes', 'Delta Keyer', 'native', "CompositorNodeKeying.", None, aliases=['DeltaKeyer'], nodes=['CompositorNodeKeying'],
     priority=3, fidelity='~85%'))
A(_e('fusion', 'Nodes', 'Dissolve', 'kit', "Cross-fade: keyed opacity of the top layer.", 'core.key_opacity', aliases=['溶解'],
     priority=3, fidelity='~99%'))
A(_e('fusion', 'Nodes', 'Color Gain', 'kit', "Per-channel gain / lift / gamma.", 'fx.levels / fx.color_matrix', aliases=['色彩增益', 'ColorGain'],
     priority=3, fidelity='~95%'))

# =========================================================================================================== Resolve
A(_e('resolve', 'OpenFX', 'Glow', 'native', _GLOW_RECIPE, 'fx.register (comp wrapper) with blur.gaussian', aliases=['发光', 'Glow (ResolveFX)'],
     nodes=_GLOW_NODES, priority=1, fidelity='~90%',
     params={'Shine Threshold': 'threshold (luma)', 'Spread': 'sigma (measure)', 'Brightness / Gain': 'intensity',
             'Gamma': 'Math POWER on the glow', 'Color Filter': 'multiply the glow colour', 'Composite Type': 'Add / Screen / Lighten',
             'Horizontal / Vertical Ratio': 'blur (sx, sy)', 'Opacity': 'glow mix'}))
A(_e('resolve', 'OpenFX', 'Lens Flare', 'custom', "Flare element sprites along the axis (see AE Lens Flare).",
     'shape.radial_gradient_layer / core.image_layer + blend="screen"', aliases=['镜头光斑'], nodes=['CompositorNodeGlare'],
     fidelity='~75%', custom_hint="Place elements at ratios t along centre->flare; key the flare position."))
A(_e('resolve', 'OpenFX', 'Film Grain', 'native', _GRAIN_RECIPE, 'core.shader_layer', aliases=['胶片颗粒'], nodes=_GRAIN_NODES,
     priority=1, fidelity='~85%',
     params={'Grain Size': 'cell px', 'Grain Strength': 'opacity', 'Grain Softness': 'blur sigma', 'Saturation': 'colour grain amount',
             'Shadows / Midtones / Highlights': 'luma-weighted opacity (ramp)', 'Film type presets': 'by eye'}))
A(_e('resolve', 'OpenFX', 'Halation', 'native',
     "Highlights (Math threshold on luma) -> big Gaussian (blur.gaussian) -> tint red/orange (ShaderNodeMix MULTIPLY) -> "
     "ShaderNodeMix SCREEN / ADD over the picture.", 'fx.register (comp wrapper)', aliases=['光晕', '光晕效果'], nodes=_GLOW_NODES,
     fidelity='~88%', params={'Threshold': 'luma threshold', 'Spread': 'sigma', 'Strength': 'mix', 'Hue / Tint': 'tint colour'}))
A(_e('resolve', 'OpenFX', 'Vignette', 'kit', "Elliptical darkening in frame coordinates.",
     'fx.vignette(amount, radius, softness, color, center=(cx, cy))', aliases=['暗角'], priority=1, fidelity='~93%',
     params={'Size': 'radius (0..1 of the half-frame ellipse)', 'Softness': 'softness', 'Amount / Opacity': 'amount',
             'Roundness / Anamorphism': 'kit is frame-aspect ellipse only: Roundness 1 (circle) -> custom',
             'Center X / Y': 'center (0..1)', 'Color': 'color', 'Blend (Multiply vs Normal)': 'kit lerps to the colour (normal)'},
     notes="Falloff curve is smoothstep in the kit; Resolve's falloff shape is not documented."))
A(_e('resolve', 'OpenFX', 'Mosaic', 'kit', "Cell mean (CompositorNodePixelate underneath).", 'fx.pixelate((cx, cy))', aliases=['马赛克'],
     nodes=['CompositorNodePixelate'], fidelity='~96%', params={'Pixel Frequency / Size': 'cx, cy px', 'Smoothness': 'fx.blur after'}))
A(_e('resolve', 'OpenFX', 'Prism Blur', 'kit', "Per-channel offset plus blur.", 'fx.chromatic_aberration(amount, angle) + fx.blur',
     aliases=['棱镜模糊'], fidelity='~85%', params={'Strength / Angle': 'amount, angle', 'Blur': 'fx.blur sigma'}))
A(_e('resolve', 'OpenFX', 'Directional Blur', 'native', _DBLUR_LINEAR, 'fx.register (comp wrapper)', aliases=['方向模糊'],
     nodes=['CompositorNodeDBlur', 'CompositorNodeTranslate'], fidelity='~90%',
     params={'Strength / Length': 'L px', 'Angle': 'deg -> a'}))
A(_e('resolve', 'OpenFX', 'Radial Blur', 'native', "CompositorNodeDBlur Rotation (spin) about Center; see AE Radial Blur.",
     'fx.register (comp wrapper)', aliases=['径向模糊'], nodes=['CompositorNodeDBlur'], fidelity='~88%'))
A(_e('resolve', 'OpenFX', 'Zoom Blur', 'native', "CompositorNodeDBlur Scale (zoom) about Center.", 'fx.register (comp wrapper)',
     aliases=['缩放模糊'], nodes=['CompositorNodeDBlur'], fidelity='~88%'))
A(_e('resolve', 'OpenFX', 'Gaussian Blur', 'kit', "Calibrated Gaussian.", 'fx.blur(sigma)', aliases=['高斯模糊'],
     nodes=['CompositorNodeBlur'], fidelity='~96%', params={'Strength': 'sigma (measure)', 'H/V ratio': '(sx, sy)'}))
A(_e('resolve', 'OpenFX', 'Box Blur', 'native', "CompositorNodeBlur Type 'Flat'.", None, aliases=['方框模糊'],
     nodes=['CompositorNodeBlur'], priority=3, fidelity='~95%'))
A(_e('resolve', 'OpenFX', 'Light Rays', 'native', "CompositorNodeGlare 'Sun Beams'.", 'fx.register (comp wrapper)', aliases=['光线'],
     nodes=['CompositorNodeGlare'], fidelity='~85%'))
A(_e('resolve', 'OpenFX', 'Aperture Diffraction', 'native', "CompositorNodeGlare 'Streaks' / 'Kernel' (custom kernel image).",
     None, aliases=['光圈衍射'], nodes=['CompositorNodeGlare'], priority=3, fidelity='~70%'))
A(_e('resolve', 'OpenFX', 'Tilt-Shift Blur', 'native',
     "CompositorNodeBokehBlur with a gradient in Mask (variable size), or mix(sharp, fx.blur) by a gradient matte.",
     'fx.blur + core.matte(gradient)', aliases=['移轴模糊'], nodes=['CompositorNodeBokehBlur'], fidelity='~88%'))
A(_e('resolve', 'OpenFX', 'Lens Blur', 'native', "CompositorNodeBokehBlur + CompositorNodeBokehImage.", None, aliases=['镜头模糊'],
     nodes=['CompositorNodeBokehBlur', 'CompositorNodeBokehImage'], priority=3, fidelity='~85%'))
A(_e('resolve', 'OpenFX', 'Sharpen', 'native', "Unsharp mask recipe (see AE Unsharp Mask) or CompositorNodeFilter 'Box Sharpen'.",
     None, aliases=['锐化', 'Soften & Sharpen'], nodes=['CompositorNodeFilter'], priority=3, fidelity='~85%'))
A(_e('resolve', 'OpenFX', 'Edge Detect', 'native', "CompositorNodeFilter 'Sobel' / 'Prewitt' / 'Kirsch'.", None, aliases=['边缘检测'],
     nodes=['CompositorNodeFilter'], priority=3, fidelity='~85%'))
A(_e('resolve', 'OpenFX', 'Mirrors', 'native', "CompositorNodeFlip + half-plane masks.", None, aliases=['镜像'],
     nodes=['CompositorNodeFlip'], priority=3, fidelity='~95%'))
A(_e('resolve', 'OpenFX', 'Warper', 'custom', "Point-based warp: UV map baked in numpy -> CompositorNodeMapUV.", None,
     aliases=['变形器'], nodes=['CompositorNodeMapUV'], priority=3, fidelity='~85%',
     custom_hint="Thin-plate spline from the pins in numpy -> UV image -> MapUV."))
A(_e('resolve', 'OpenFX', 'Stop Motion', 'native', "F-curve modifier STEPPED (see Posterize Time).", None, aliases=['定格动画'],
     nodes=['FModifier:STEPPED'], priority=3, fidelity='~97%'))
A(_e('resolve', 'OpenFX', 'Film Damage', 'custom', "Scratches, dust, flicker: sprite / noise layers.",
     'grain.grain_layer + core.key_table opacity flicker', aliases=['胶片损坏', 'Analog Damage', '模拟信号损坏'], priority=3,
     fidelity='~80%', custom_hint="Random vertical line layers (core.line_layer) per frame + dust sprites + opacity flicker."))
A(_e('resolve', 'OpenFX', 'Transform', 'kit', "Same as Fusion Transform (Resolve inspector Zoom / Position / Rotation).",
     'anim.key_position / key_scale / key_rotation', aliases=['变换', 'Inspector Transform', '检查器变换'], priority=3,
     fidelity='~99%'))


# ===================================================================================================== kit updates
# Rows that a later toolkit module turned into a one-line kit call (wave 5, 2026-12-03). Applied on top of the rows above, so
# the original research text stays readable in git history; `_update` replaces only the fields given.

def _update(source, name, **fields):
    hits = [e for e in ENTRIES if e['source'] == source and e['name'] == name]
    if len(hits) != 1:
        raise KeyError(f'translate_data._update: {source}/{name}: {len(hits)} rows')
    e = hits[0]
    if 'nodes' in fields:
        fields['bl_idnames'] = list(fields.pop('nodes'))
    e.update(fields)
    if e['route'] != 'custom' and 'custom_hint' not in fields:
        e['custom_hint'] = None
    return e


_W = ('CompositorNodeImageCoordinates', 'ShaderNodeSeparateXYZ', 'ShaderNodeMath', 'CompositorNodeSeparateColor',
      'CompositorNodeCombineColor')
_WIPE_TXT = ("Comp-stage effect from blender2dkits.wipes (native Image Coordinates + Math nodes; every value editable in the "
             "node editor): multiplies the layer's premultiplied RGBA by a coverage, so it works on layers, groups, "
             "adjustment layers and precomps. completion 0..100 keyable; 0 % untouched, 100 % fully transparent.")

_update('ae', 'Linear Wipe', route='kit', blender=_WIPE_TXT,
        kit="fx.linear_wipe(completion, angle=90, feather=0, box=None)  (one plain layer: mask.add_mask(L, 'gradient') is cheaper)",
        nodes=_W, fidelity='~98%',
        params={'Transition Completion': 'completion (percent, keyable)',
                'Wipe Angle': 'angle deg, AE convention (90 = left -> right, 0 = bottom -> top)',
                'Feather': 'feather px (linear ramp width)'},
        notes='Half-alpha line within 0.01 px of the formula (tests/wipes). The wipe uses the frame or a static box=, not '
              "the layer's live bounds.")
_update('ae', 'Radial Wipe', route='kit', blender=_WIPE_TXT,
        kit="fx.radial_wipe(completion, start_angle=0, center=(x, y), wipe='clockwise', feather=0)", nodes=_W, fidelity='~97%',
        params={'Transition Completion': 'completion', 'Start Angle': "start_angle deg (0 = 12 o'clock)",
                'Wipe Center': 'center px (None = box centre)', 'Wipe': "wipe 'clockwise' / 'counterclockwise' / 'both'",
                'Feather': 'feather px along the arc'},
        notes='Visible sector = 360 * (1 - c) within 0.002 (tests/wipes).')
_update('ae', 'Venetian Blinds', route='kit', blender=_WIPE_TXT,
        kit='fx.venetian_blinds(completion, direction=0, width=10, feather=0)', nodes=_W, fidelity='~96%',
        params={'Transition Completion': 'completion',
                'Direction': 'direction deg (Linear Wipe convention; 0 = horizontal stripes, assumed to match AE)',
                'Width': 'width px (stripe period)', 'Feather': 'feather px'},
        notes='Stripe period = width exactly. Direction 0 orientation not checked against AE.')
_update('ae', 'Iris Wipe', route='kit', blender=_WIPE_TXT,
        kit='fx.iris_wipe(completion, center=(x, y), feather=0, points=0, rotation=0, invert=False)', nodes=_W,
        fidelity='~95%',
        params={'Iris Center': 'center px', 'Iris Points': 'points (0 = circle, >= 3 regular polygon)',
                'Outer Radius': 'driven by completion (100 % = the farthest box corner); invert=True keeps the inside',
                'Rotation': 'rotation deg', 'Feather': 'feather px', 'Use Inner Radius': 'not supported (star iris)'})
_update('ae', 'Block Dissolve', route='kit', blender=_WIPE_TXT,
        kit='fx.block_dissolve(completion, block_width, block_height, feather=0, soft_edges=False, seed=0)',
        nodes=_W + ('ShaderNodeCombineXYZ', 'ShaderNodeTexWhiteNoise', 'CompositorNodeBlur'), fidelity='~92%',
        params={'Transition Completion': 'completion', 'Block Width / Height': 'block_width / block_height px',
                'Feather': 'feather px (sigma = feather / 2.5, a guess)', 'Soft Edges': 'soft_edges'},
        notes="One White Noise value per block (seeded): monotone, deterministic, the count is about c (binomial), and the "
              "order differs from AE's.")
_update('ae', 'Gradient Wipe', route='kit', blender=_WIPE_TXT,
        kit="fx.gradient_wipe(completion, softness, gradient=map | 'linear' | 'radial', invert=False); a layer as the "
            "gradient: wipes.gradient_wipe_layer(target, grad_layer, ...)",
        nodes=_W + ('CompositorNodeImage', 'CompositorNodeScale'), fidelity='~97%',
        params={'Transition Completion': 'completion', 'Transition Softness': 'softness percent',
                'Gradient Layer': 'gradient (image name / PNG / numpy array) or gradient_wipe_layer',
                'Gradient Placement': 'Stretch only (bilinear)', 'Invert Gradient': 'invert'})
_update('ae', 'CC Radial ScaleWipe', kit='fx.iris_wipe(completion, center, feather)  (also on groups)')

for _name, _call, _al, _fid in (
        ('Edge Wipe', 'fx.linear_wipe(completion, angle, feather)', ['边缘划像'], '~95%'),
        ('Clock Wipe', "fx.radial_wipe(completion, start_angle, center, wipe='clockwise', feather)", ['时钟划像'], '~95%'),
        ('Venetian Blind Wipe', 'fx.venetian_blinds(completion, direction, width, feather)', ['百叶窗划像'], '~95%'),
        ('Iris', 'fx.iris_wipe(completion, center, feather, points=, rotation=)',
         ['Oval Iris', 'Square Iris (points=4, rotation=45)', 'Diamond Iris (points=4)', 'Pentagon Iris', 'Hexagon Iris',
          'Triangle Iris', '光圈划像'], '~93%'),
        ('Center Wipe', 'fx.gradient_wipe(completion, softness, gradient=<numpy map>)', ['Barn Door Wipe', '中心划像'], '~93%')):
    A(_e('resolve', 'Video Transitions', _name, 'kit',
         _WIPE_TXT + ' Key completion 0 -> 100 on the outgoing clip layer over the transition.', _call, aliases=_al,
         nodes=_W, priority=2, fidelity=_fid))


_MB = ('CompositorNodeDBlur', 'ShaderNodeMath', 'CompositorNodeSeparateColor', 'CompositorNodeCombineColor')
_MB_TXT = ("Comp-stage effect from blender2dkits.motionfx: two native Directional Blur nodes (CompositorNodeDBlur) running "
           "opposite ways, merged per premultiplied channel as (n(A+B) - I)/(2n - 1) = an exactly centred equal-weight box "
           "(no resampling); every value keyable and editable in the node editor.")
_update('ae', 'Directional Blur', route='kit', blender=_MB_TXT, pending=False, nodes=_MB, fidelity='~95%',
        kit='fx.directional_blur(length, direction=0, side="both"); keyed: fx.of(L)[i].key("length", v, f)',
        params={'Direction': 'direction deg, AE convention as is (0 = vertical streak, clockwise)',
                'Blur Length': 'length px = the whole streak, half each side (DIRECTIONAL_LENGTH_SCALE = 1, a guess)'},
        notes='Streak length / direction within 0.01 px of the formula (tests/motionfx). Box kernel; AE ends are softer.')
_update('ae', 'Radial Blur', route='kit', blender=_MB_TXT, pending=False, nodes=_MB + ('ShaderNodeCombineXYZ',),
        fidelity='~93%',
        kit='fx.radial_blur(amount, center=(x / W, y / H), type="spin" | "zoom", quality="high" | "low")',
        params={'Amount': 'amount (spin: degrees of total arc; zoom: S = 1 + amount / 100; both guesses)',
                'Center': 'center=(x / W, y / H)', 'Type': 'type', 'Antialiasing (Best Quality)': 'quality'})
_update('ae', 'CC Radial Fast Blur', route='kit', blender=_MB_TXT, pending=False, nodes=_MB + ('ShaderNodeCombineXYZ',),
        kit='fx.radial_blur(amount, center=, type="zoom", side="one")')
_update('ae', 'Motion Blur', route='kit', pending=False, nodes=[],
        blender="Eevee's own motion blur (scene.render.use_motion_blur, motion_blur_shutter = angle / 360, position "
                "START / CENTER / END), per layer through ViewLayer.use_motion_blur: the switch gives the layer its own "
                "view layer.",
        kit='motionfx.motion_blur(layer_or_None, shutter_angle=180, shutter_phase=None, samples=16, steps=1)',
        fidelity='~92%',
        params={'Shutter Angle': 'shutter_angle', 'Shutter Phase': 'shutter_phase (0 / -angle/2 / -angle only)',
                'Samples Per Frame': 'steps', 'Motion Blur switch': 'target layer (None = whole frame)'},
        notes='Measured: a bar moving 40 px/frame gets a 20 px ramp at 180 deg (tests/motionfx). Blurs object / rig '
              'motion (and keyed material values with steps > 1); keyed compositor parameters are not blurred. Shutter '
              'is scene-wide.')
_update('ae', 'Posterize Time', route='kit', pending=False, nodes=['FModifier:STEPPED'], fidelity='~98%',
        blender="F-curve Stepped Interpolation modifier (k2d_posterize_time) on every keyed curve of the layer, its pivot, "
                "material and effect parameters; frame_step = scene fps / fps.",
        kit='motionfx.posterize_time(L, fps, offset=None); fps=None removes it',
        params={'Frame Rate': 'fps (frame_step = scene fps / fps, offset = scene start)'})
_update('fusion', 'Directional Blur', route='kit', blender=_MB_TXT, pending=False, nodes=_MB + ('ShaderNodeCombineXYZ',),
        fidelity='~95%', kit='fx.directional_blur(length, angle, side="one" | "both"); Radial / Zoom: fx.radial_blur(..., type=)',
        params={'Type': 'Linear -> side="one"; Centered -> "both"; Radial -> fx.radial_blur type="spin"; '
                        'Zoom -> type="zoom"'})
_update('resolve', 'Directional Blur', route='kit', blender=_MB_TXT, pending=False, nodes=_MB, fidelity='~95%',
        kit='fx.directional_blur(length, angle)')
_update('resolve', 'Radial Blur', route='kit', blender=_MB_TXT, pending=False, nodes=_MB + ('ShaderNodeCombineXYZ',),
        fidelity='~93%', kit='fx.radial_blur(amount, center=, type="spin")')
_update('resolve', 'Zoom Blur', route='kit', blender=_MB_TXT, pending=False, nodes=_MB + ('ShaderNodeCombineXYZ',),
        fidelity='~93%', kit='fx.radial_blur(amount, center=, type="zoom")')
_update('resolve', 'Stop Motion', route='kit', kit='motionfx.posterize_time(L, fps)', pending=False)


_DUV = ('CompositorNodeMapUV', 'CompositorNodeImageCoordinates', 'ShaderNodeMath', 'ShaderNodeSeparateXYZ', 'ShaderNodeCombineXYZ')
_D_TXT = ("Comp-stage effect from blender2dkits.distortfx built from native compositor nodes (every value keyable and editable "
          "in the node editor); positions in frame px, y down.")
_update('ae', 'Turbulent Displace', route='kit', blender=_D_TXT + " Noise Texture (4D fBM) -> Displace.",
        kit="fx.turbulent_displace(amount, size, offset=(x, y), complexity, evolution, displacement='turbulent')",
        nodes=('CompositorNodeImageCoordinates', 'ShaderNodeSeparateXYZ', 'ShaderNodeCombineXYZ', 'ShaderNodeMath',
               'ShaderNodeTexNoise', 'CompositorNodeDisplace'), fidelity='~90%',
        params={'Displacement': "displacement='turbulent' | 'bulge' | 'twist' | 'horizontal' | 'vertical' (Smoother / Cross "
                                "not supported)",
                'Amount': 'amount px (TURB_GAIN 4, a guess)', 'Size': 'size px', 'Offset (Turbulence)': 'offset = AE offset - '
                'layer centre', 'Complexity': 'complexity', 'Evolution': 'evolution deg (keyable, smooth)',
                'Pinning': 'not supported'},
        notes='Same parameters = same frame; every displacement stays within amount (tests/distortfx). The noise itself '
              "is Blender's, so the pattern differs from AE's; the look (scale, strength, motion) matches.")
_update('ae', 'Corner Pin', route='kit', blender=_D_TXT + " Corner Pin node; the source -> pins homography is solved in nodes.",
        kit='fx.corner_pin(ul, ur, ll, lr, source=layer_rect)', nodes=('CompositorNodeCornerPin', 'ShaderNodeMath',
                                                                       'ShaderNodeCombineXYZ'), fidelity='~98%',
        params={'Upper Left / Upper Right / Lower Left / Lower Right': 'px pairs (keys ul_x ... lr_y)',
                'Layer rect': 'source=(x, y, w, h)'},
        notes='Pins land within 0.2 px (tests/distortfx). With keyed pins a few part-covered edge pixels differ.')
_update('ae', 'Optics Compensation', route='kit', blender=_D_TXT + " Map UV with a circular closed-form lens model.",
        kit="fx.optics_compensation(fov, reverse=False, center=None, orientation='horizontal', chromatic=0)", nodes=_DUV,
        fidelity='~90%',
        params={'Field Of View': 'fov deg', 'Reverse Lens Distortion': 'reverse', 'FOV Orientation': 'orientation',
                'View Center': 'center px', 'Optimal Pixels / Resize': 'not supported'},
        notes="Map UV, circular; the lens model (rectilinear <-> equidistant) is a guess. Blender's Lens Distortion node is "
              'elliptical on non-square frames and frame-centred (measured), so it is only used by fx.lens_distortion.')
_update('ae', 'Wave Warp', route='kit', blender=_D_TXT + " Map UV; time from the native Scene Time node (no keys needed).",
        kit="fx.wave_warp(wave_type='sine', height=10, width=40, direction=90, speed=1, phase=0)",
        nodes=_DUV + ('CompositorNodeSceneTime',), fidelity='~95%',
        params={'Wave Type': 'sine / square / triangle / sawtooth (others not supported)', 'Wave Height': 'height px',
                'Wave Width': 'width px', 'Direction': 'direction deg', 'Wave Speed': 'speed (cycles / s, Scene Time)',
                'Phase': 'phase deg', 'Pinning': 'not supported'})
_update('ae', 'Bulge', route='kit', blender=_D_TXT + " Map UV.", kit='fx.bulge(center, radius=(rx, ry), height)',
        nodes=_DUV, fidelity='~90%', aliases=['凸出', 'CC Lens'],
        params={'Horizontal / Vertical Radius': 'radius=(rx, ry) px', 'Bulge Center': 'center px',
                'Bulge Height': 'height (BULGE_GAIN 0.5, a guess)', 'Taper Radius': 'not supported'},
        notes='Pixels outside the radius exactly unchanged.')
_update('fusion', 'Corner Positioner', route='kit', blender=_D_TXT, kit='fx.corner_pin(ul, ur, ll, lr, source=layer_rect)',
        nodes=('CompositorNodeCornerPin', 'ShaderNodeMath', 'ShaderNodeCombineXYZ'), fidelity='~98%')
_update('fusion', 'Lens Distort', route='kit', blender=_D_TXT + ' Lens Distortion node passed through.',
        kit='fx.lens_distortion(distortion, chromatic=0, fit=False)', nodes=['CompositorNodeLensdist'], fidelity='~88%')
_d = [e for e in ENTRIES if e['source'] == 'fusion' and e['name'] == 'Displace'][0]
_d['params'] = dict(_d['params'], **{'Fast Noise as the map': 'fx.turbulent_displace(...)'})
A(_e('resolve', 'OpenFX', 'Lens Distortion', 'kit', _D_TXT + ' Lens Distortion node passed through.',
     'fx.lens_distortion(distortion, chromatic=0, fit=False)', aliases=['镜头畸变', 'Lens Correction'],
     nodes=['CompositorNodeLensdist'], priority=2, fidelity='~88%',
     params={'Distortion': 'distortion (rho_o = (1 + d) rho_s / (1 + d rho_s^2), measured)', 'Chromatic': 'chromatic',
             'Fit': 'fit'},
     notes='Frame-centred, elliptical on non-square frames (measured). For a circular lens use fx.optics_compensation.'))

_L_TXT = "Comp-stage effect from blender2dkits.lookfx built from native compositor nodes; every value keyable."
_GLOW_N = ('ShaderNodeMath', 'CompositorNodeSeparateColor', 'CompositorNodeCombineColor', 'CompositorNodeBlur',
           'CompositorNodeAlphaOver')
_update('ae', 'Glow', route='kit', blender=_L_TXT + ' Luma threshold -> calibrated Gaussian (blur.gaussian) -> x intensity '
        '-> add / screen / lighten over the original. (The Glare node cannot follow a radius in px or Glow Dimensions.)',
        kit="fx.ae_glow(threshold, radius, intensity, softness=0.05, composite='behind', operation='add', colors='original', "
            "color_a=, color_b=, dimensions='both')", nodes=_GLOW_N, fidelity='~93%',
        params={'Glow Threshold': 'threshold = % / 100 (luma of the straight colour)',
                'Glow Radius': 'radius (sigma = 0.5 * radius, GLOW_SIGMA_PER_RADIUS, a guess)', 'Glow Intensity': 'intensity',
                'Composite Original': "'behind' / 'on_top' / 'none'", 'Glow Operation': "operation 'add' / 'screen' / 'lighten'",
                'Glow Colors': "colors='original' or 'ab' with color_a / color_b", 'Glow Dimensions': 'dimensions',
                'Glow Based On Alpha': 'fx.glow', 'Color Looping': 'not supported'},
        notes='Within 1.9 code values of a true Gaussian of the thresholded picture (tests/lookfx).')
_update('ae', 'Hue/Saturation', route='kit', blender=_L_TXT + ' HSL Separate / Combine Color (Photoshop saturation formula).',
        kit='fx.hue_saturation(hue, saturation, lightness, colorize=0, colorize_hue=, colorize_saturation=25, '
            'colorize_lightness=)',
        nodes=('CompositorNodeSeparateColor', 'CompositorNodeCombineColor', 'CompositorNodePremulKey', 'ShaderNodeMath'),
        fidelity='~96%',
        params={'Master Hue': 'hue deg', 'Master Saturation': 'saturation -100..100',
                'Master Lightness': 'lightness -100..100 (mix toward black / white)',
                'Colorize': 'colorize=1 + colorize_hue / _saturation / _lightness',
                'Channel Range': 'CompositorNodeHueCorrect by hand'},
        notes='Within 0.57 code values of colorsys HSL references (tests/lookfx). fx.hue_rotate is the W3C matrix (differs).')
_update('ae', 'Curves', route='kit', blender=_L_TXT + ' RGB Curves node.',
        kit="fx.curves(rgb=[(x, y), ...], r=, g=, b=, mix=1, interpolation='smooth')  (points 0..1)",
        nodes=['CompositorNodeCurveRGB'], fidelity='~95%',
        params={'RGB': 'rgb=', 'Red / Green / Blue': 'r= / g= / b=', 'Alpha': "fx.component_transfer(a=('table', ...))"},
        notes='Master first, then channel (measured). Control points within 0.75 code values; between them 4.5-9.9 from '
              'a natural spline.')
_update('ae', 'Fractal Noise', route='kit', blender='Layer builder (lookfx): node group blender2dkits.fractal_noise (Noise '
        'Texture 4D fBM) in the layer material; k2d_kind fractal_noise.',
        kit="lookfx.fractal_noise_layer(name, rect, fractal_type, contrast, brightness, scale, complexity, sub_influence, "
            "sub_scaling, evolution, offset, rotation, invert, seed, colors) + lookfx.key_fractal_noise(L, evolution=, "
            "frame=, curve='linear')",
        nodes=['ShaderNodeTexNoise', 'ShaderNodeMath'], fidelity='~90%',
        params={'Fractal Type': 'basic / turbulent', 'Contrast / Brightness': 'AE numbers', 'Scale': 'scale px (= AE %)',
                'Complexity': 'complexity (Detail = complexity - 1)', 'Sub Influence': 'sub_influence %',
                'Sub Scaling': 'sub_scaling %', 'Evolution': 'evolution deg (key it linearly to animate)',
                'Offset Turbulence': 'offset (x, y) px', 'Rotation': 'rotation', 'Invert': 'invert', 'Random Seed': 'seed'},
        notes="Blender's noise, so the pattern differs from AE's; contrast / brightness / scale / motion match the look.")
_update('ae', 'Add Grain', route='kit', blender=_L_TXT + ' 4D Noise Texture with W = Scene Time frame (+ 1000 * seed), '
        'blurred for size.',
        kit='fx.film_grain(intensity, size, softness, saturation, shadows=, midtones=, highlights=, seed=0, animated=1)',
        nodes=('CompositorNodeImageCoordinates', 'ShaderNodeTexNoise', 'CompositorNodeSceneTime', 'ShaderNodeMath',
               'CompositorNodeBlur'), fidelity='~90%',
        params={'Intensity': 'intensity (stdev = 0.04 * intensity, a guess)', 'Size': 'size px', 'Softness': 'softness',
                'Saturation': 'saturation', 'Tonal weights': 'shadows / midtones / highlights', 'Random Seed': 'seed',
                'Animation Speed 0': 'animated=0'})
_update('fusion', 'Glow', route='kit', blender=_L_TXT, kit='fx.ae_glow(threshold, radius, intensity)', nodes=_GLOW_N,
        fidelity='~92%', params={'Glow Size': 'radius', 'Apply Mode Merge Under': "composite='on_top'"})
_update('fusion', 'Soft Glow', route='kit', blender=_L_TXT, kit="fx.ae_glow(threshold, radius, intensity, operation='screen')",
        nodes=_GLOW_N, fidelity='~90%')
_update('fusion', 'Fast Noise', route='kit', blender='Layer builder (lookfx), see AE Fractal Noise.',
        kit='lookfx.fractal_noise_layer(...)', nodes=['ShaderNodeTexNoise', 'ShaderNodeMath'], fidelity='~90%',
        params={'Detail': 'complexity = Detail + 1', 'Contrast / Brightness': 'x 100', 'Seethe': 'evolution = 360 * Seethe',
                'Seethe Rate': 'key evolution linearly', 'Angle': 'rotation = -Angle', 'Gradient': 'colors'})
_update('fusion', 'Film Grain', route='kit', blender=_L_TXT, kit='fx.film_grain(...)', fidelity='~90%',
        nodes=('ShaderNodeTexNoise', 'CompositorNodeSceneTime', 'ShaderNodeMath', 'CompositorNodeBlur'),
        params={'Monochrome': 'saturation=0', 'Lock Seed': 'animated=0'})
_update('resolve', 'Glow', route='kit', blender=_L_TXT, kit='fx.ae_glow(threshold, radius, intensity, operation=)',
        nodes=_GLOW_N, fidelity='~92%',
        params={'Shine Threshold': 'threshold', 'Spread': 'radius', 'Brightness / Gain': 'intensity',
                'Composite Type': 'operation', 'H/V Ratio': 'dimensions (extremes only)'})
_update('resolve', 'Film Grain', route='kit', blender=_L_TXT, kit='fx.film_grain(...)', fidelity='~90%',
        nodes=('ShaderNodeTexNoise', 'CompositorNodeSceneTime', 'ShaderNodeMath', 'CompositorNodeBlur'),
        params={'Strength / Size / Softness / Saturation / Shadows, Midtones, Highlights': 'one to one'})
A(_e('fusion', 'Nodes', 'Color Curves', 'kit', _L_TXT + ' RGB Curves node.', 'fx.curves(r=, g=, b=)',
     aliases=['颜色曲线', 'ColorCurves'], nodes=['CompositorNodeCurveRGB'], priority=2, fidelity='~95%'))
A(_e('resolve', 'Color page', 'Custom Curves', 'kit', _L_TXT + ' RGB Curves node.', 'fx.curves(rgb=, r=, g=, b=)',
     aliases=['自定义曲线'], nodes=['CompositorNodeCurveRGB'], priority=2, fidelity='~93%',
     notes='The luma-only Y curve and Soft Clip are not supported.'))

# Wave 6 (2026-12-03): gradefx, genfx, stylefx ship these as kit calls. Rows from each agent's rows.json.
_e_ = _update('ae', 'Color Balance', route='kit', kit='fx.color_balance(shadow_red=0, shadow_green=0, shadow_blue=0, midtone_red=0, midtone_green=0, midtone_blue=0, highlight_red=0, highlight_green=0, highlight_blue=0, preserve_luminosity=0)  # gradefx', params={'Shadow/Midtone/Highlight Red/Green/Blue Balance': '<range>_<channel> = the slider, -100..100 (shadow_red, midtone_green, highlight_blue ...)', 'Preserve Luminosity': 'preserve_luminosity=1 (HSL lightness kept)'}, fidelity='~92%', notes="GIMP's published model of Photoshop Color Balance: masks over HSL lightness (ramps 0.25 wide at 0.333 / 0.667, x 0.7), c += slider / 100 * mask. Adobe's own formula is not published. Nodes: Separate / Combine Color (HSL), Math.")
_e_['blender'] = 'Kit module gradefx (docs/reference/effects_2d/gradefx.md). Native recipe: ' + _e_['blender']
_e_ = _update('ae', 'Lumetri Color', route='kit', kit='fx.lumetri(exposure=0, contrast=0, highlights=0, shadows=0, whites=0, blacks=0, temperature=0, tint=0, saturation=100, vibrance=0, faded_film=0, sharpen=0)  # gradefx; + fx.curves, fx.hue_curves, fx.vignette, fx.color_corrector for the other panels', params={'Exposure': 'exposure (stops; exact, linear light via Exposure node)', 'Contrast': 'contrast (factor 1 + C/100 * 0.6 about 0.5; guess)', 'Highlights / Shadows / Whites / Blacks': 'highlights / shadows / whites / blacks (tone polynomials; guess)', 'Temperature / Tint': 'temperature / tint (Color Balance node White Point; mired 1.0 / tint 1.5 per unit; guess)', 'Saturation': 'saturation (0..200, 100 = unchanged)', 'Vibrance': 'vibrance', 'Faded Film': 'faded_film', 'Sharpen': 'sharpen (0..100; unsharp sigma 1 px)', 'RGB Curves / Hue Saturation Curves': 'fx.curves / fx.hue_curves', 'Color Wheels': 'fx.color_corrector', 'Vignette': 'fx.vignette'}, fidelity='~85%', notes='Exposure exact; tone / temperature / vibrance scales are look guesses (module constants LUMETRI_*). Not covered: Input LUT, Creative Look, HSL Secondary, auto tone.')
_e_['blender'] = 'Kit module gradefx (docs/reference/effects_2d/gradefx.md). Native recipe: ' + _e_['blender']
_e_ = _update('fusion', 'Color Corrector', route='kit', kit='fx.color_corrector(master_gain=1, master_lift=0, master_gamma=1, master_contrast=1, master_saturation=1, master_brightness=0, shadows_*, midtones_*, highlights_*, shadows_end=0.2, highlights_start=0.7, hue=0, blend=1)  # gradefx', params={'Master / Shadows / Midtones / Highlights: Gain / Lift / Gamma / Contrast / Saturation / Brightness': '<range>_<control> (master_gain, shadows_lift, midtones_gamma ...); lift = c (1 - lift) + lift', 'Ranges': 'shadows_end (Midtones Start), highlights_start (Midtones End)', 'Hue': 'hue = turns * 360 (degrees)', 'Blend': 'blend'}, fidelity='~88%', notes="ONE CompositorNodeColorCorrection node (tested vs its formula, 0.6 code values). Fixed linear range hand-overs 0.2 wide instead of Fusion's spline ranges; no per-channel wheels (use fx.color_balance).")
_e_['blender'] = 'Kit module gradefx (docs/reference/effects_2d/gradefx.md). Native recipe: ' + _e_['blender']
_e_ = _update('fusion', 'Hue Curves', route='kit', kit="fx.hue_curves(hue=[(h, y), ...], saturation=[...], luminance=[...], mix=1, interpolation='smooth')  # gradefx", params={'Hue': 'hue curve: y = 0.5 + shift degrees / 360', 'Saturation': 'saturation curve: S *= 2 y', 'Luminance': 'luminance curve: V *= 2 y (HSV value)', 'Red / Green / Blue / Suppress curves': 'not covered'}, fidelity='~92%', notes='CompositorNodeHueCorrect; points (hue 0..1, y 0..1), y 0.5 = unchanged; the curve wraps (hue 0 / 1 ends added).')
_e_['blender'] = 'Kit module gradefx (docs/reference/effects_2d/gradefx.md). Native recipe: ' + _e_['blender']
_e_ = _update('ae', 'Unsharp Mask', route='kit', kit='fx.unsharp_mask(amount=50, radius=1, threshold=0)  # gradefx', params={'Amount': 'amount (percent)', 'Radius': 'radius px; sigma = radius * UNSHARP_SIGMA_PER_RADIUS (1.0, guess)', 'Threshold': 'threshold (8-bit levels)'}, fidelity='~95%', notes='c + amount/100 * (c - gaussian) where |c - blur| > threshold / 255 (hard gate, per channel), on premultiplied RGB; tested vs numpy 1.1 code values.')
_e_['blender'] = 'Kit module gradefx (docs/reference/effects_2d/gradefx.md). Native recipe: ' + _e_['blender']
_e_ = _update('resolve', 'Halation', route='kit', kit="fx.halation(threshold=0.7, spread=20, strength=0.6, softness=0.1, color=(1, 0.25, 0.06), mode='screen')  # gradefx", params={'Threshold': 'threshold (+ softness ramp)', 'Spread': 'spread (sigma px; Resolve unit unknown, by eye)', 'Strength': 'strength', 'Hue / Tint': 'color (static)'}, fidelity='~88%', notes='luma threshold -> calibrated Gaussian -> tint -> screen / add on premultiplied RGBA.')
_e_['blender'] = 'Kit module gradefx (docs/reference/effects_2d/gradefx.md). Native recipe: ' + _e_['blender']
_e_ = _update('resolve', 'Sharpen', route='kit', kit='fx.unsharp_mask(amount, radius, threshold)  # gradefx', params={'Amount': 'amount (percent)', 'Radius': 'radius px'}, fidelity='~85%', notes="Same unsharp mask as AE Unsharp Mask (CompositorNodeFilter 'Box Sharpen' remains a native alternative).")
_e_['blender'] = 'Kit module gradefx (docs/reference/effects_2d/gradefx.md). Native recipe: ' + _e_['blender']
_e_ = _update('ae', '4-Color Gradient', route='kit', kit='genfx.four_color_gradient_layer(name, rect, points=[(x, y) x4], colors=[c x4], blend_amount=100); genfx.key_four_color_gradient(L, points=, colors=, blend_amount=, frame=)', params={'Points 1-4': 'points=[(x, y), ...] frame px', 'Colors 1-4': 'colors=[...]', 'Blend': 'blend_amount (exponent p = 200 / blend_amount, a guess)', 'Jitter': 'not built: fx.noise(0.01) for dither', 'Opacity / Blending Mode': 'layer opacity= / blend= (CSS names)'}, fidelity='~85%', notes='Inverse-distance weights w_i = ((dmin + eps) / (d_i + eps))^p on sRGB code values, node group blender2dkits.four_color_gradient in the layer material; within 0.62 code values of a numpy reference (tests/genfx). The Blend -> p mapping is a guess.')
_e_['blender'] = 'Kit module genfx (docs/reference/effects_2d/genfx.md). Native recipe: ' + _e_['blender']
_e_ = _update('ae', 'Cell Pattern', route='kit', kit="genfx.cell_pattern_layer(name, rect, cell_type='bubbles', size=60, disperse=1, contrast=100, overflow='clip', invert=False, offset=None, evolution=0, seed=0, colors=None); genfx.key_cell_pattern(L, evolution=, frame=, curve='linear')", params={'Cell Pattern': 'cell_type: bubbles / crystals / plates / crystallize / pillow / tubular (HQ, Static, Mixed variants map to their base)', 'Size': 'size px', 'Disperse': 'disperse (Voronoi Randomness, clamped to 1)', 'Contrast': 'contrast', 'Overflow': "overflow 'clip' / 'soft_clamp' / 'wrap_back'", 'Invert': 'invert', 'Offset': 'offset=(x, y) px', 'Evolution': 'evolution deg (4D W = deg / 360)', 'Random Seed': 'seed', 'Tiling / Cycle Evolution': 'not built'}, fidelity='~80%', notes="Two 4D Voronoi Texture nodes (F1 + Distance to Edge) in node group blender2dkits.cell_pattern; cell shapes are look guesses, not compared with AE. Static Plates' fixed shade is not kept while evolving.")
_e_['blender'] = 'Kit module genfx (docs/reference/effects_2d/genfx.md). Native recipe: ' + _e_['blender']
_e_ = _update('ae', 'Noise', route='kit', kit='fx.noise(amount, color_noise=1, clip=1, seed=0, animated=1)', params={'Amount of Noise': 'amount = % / 100', 'Noise Type (Use Color Noise)': 'color_noise 1 / 0', 'Clipping (Clip Result Values)': 'clip 1 = clamp, 0 = wrap'}, fidelity='~90%', notes='White Noise Texture (4D) per integer pixel, W = scene frame (CompositorNodeSceneTime): a new pattern every frame without keys. c += amount * NOISE_GAIN * (u - 0.5), NOISE_GAIN = 1.0 is a guess.')
_e_['blender'] = 'Kit module genfx (docs/reference/effects_2d/genfx.md). Native recipe: ' + _e_['blender']
_e_ = _update('ae', 'CC Light Rays', route='kit', kit="fx.light_rays(center=(x, y), intensity=1, length=0.4, threshold=0.5, softness=0.1, warmth=0, color='white', rays_only=0, quality='high')", params={'Intensity': 'intensity = Intensity / 100', 'Center': 'center=(x, y) px', 'Radius': 'length = Radius * 0.01 (a guess)', 'Warp Softness': 'softness (roughly)', 'Color / Color from Source': 'color= (white = from source)', 'Transfer Mode None': 'rays_only=1', 'Shape / Direction / Allow Brightening': 'not built'}, fidelity='~85%', notes="CompositorNodeGlare 'Sun Beams' (Sun Position = (x / W, 1 - y / H), Size = length) x intensity x tint, added onto the layer (premultiplied plus).")
_e_['blender'] = 'Kit module genfx (docs/reference/effects_2d/genfx.md). Native recipe: ' + _e_['blender']
_e_ = _update('fusion', 'Rays', route='kit', kit='fx.light_rays(center=(x, y), intensity=, length=, threshold=)', params={'Center': 'center=(x W, (1 - y) H) px', 'Decay': 'length', 'Weight / Exposure': 'intensity = weight * exposure (look)', 'Threshold': 'threshold'}, fidelity='~85%', notes="Same Glare 'Sun Beams' wrapper as CC Light Rays (genfx).")
_e_['blender'] = 'Kit module genfx (docs/reference/effects_2d/genfx.md). Native recipe: ' + _e_['blender']
_e_ = _update('resolve', 'Light Rays', route='kit', kit='fx.light_rays(center=(x, y), intensity=, length=, threshold=, softness=, warmth=, rays_only=)', params={'Source position': 'center=(x, y) px', 'Ray Length': 'length', 'Brightness': 'intensity', 'Threshold / Softness': 'threshold / softness', 'Warmth': 'warmth -1..1', 'Rays only': 'rays_only=1'}, fidelity='~85%', notes="Same Glare 'Sun Beams' wrapper as CC Light Rays (genfx).")
_e_['blender'] = 'Kit module genfx (docs/reference/effects_2d/genfx.md). Native recipe: ' + _e_['blender']
_e_ = _update('ae', 'Lens Flare', route='kit', kit="fx.lens_flare(center=(x, y), brightness=1, type='zoom', blend_with_original=0, halo=1, ring=1, ghosts=1, streaks=1, flare_only=0)", params={'Flare Center': 'center=(x, y) px', 'Flare Brightness': 'brightness = % / 100', 'Lens Type': "type 'zoom' (50-300mm Zoom) / 'prime35' (35mm Prime) / 'prime105' (105mm Prime)", 'Blend With Original': 'blend_with_original = % / 100'}, fidelity='~75%', notes="Look-alike from native nodes: Math core / halo / ring / ghost discs on the axis flare centre -> frame centre, Glare 'Ghosts' haze and Glare 'Streaks' star; presets genfx.FLARE_TYPES are guesses by eye. AE's crisp hexagonal ghosts and exact per-lens elements are not reproduced. On a black layer use blend='add'.")
_e_['blender'] = 'Kit module genfx (docs/reference/effects_2d/genfx.md). Native recipe: ' + _e_['blender']
_e_ = _update('resolve', 'Lens Flare', route='kit', kit="fx.lens_flare(center=(x, y), brightness=1, type='zoom', halo=, ring=, ghosts=, streaks=)", params={'Position': 'center=(x, y) px', 'Brightness / Global Intensity': 'brightness', 'Preset': "nearest of type 'zoom' / 'prime35' / 'prime105'", 'Element gains': 'halo / ring / ghosts / streaks'}, fidelity='~70%', notes="Same look-alike as AE Lens Flare (genfx); Resolve's many presets and its element editor are not built.")
_e_['blender'] = 'Kit module genfx (docs/reference/effects_2d/genfx.md). Native recipe: ' + _e_['blender']
_update('ae', 'Find Edges', route='kit', kit="fx.find_edges(invert=False, blend=0, kernel='sobel')", blender="stylefx comp effect: CompositorNodePremulKey (To Straight) -> CompositorNodeFilter Type 'Sobel' (or Prewitt / Kirsch / Laplace) on the straight colour -> 1 - e (or e) -> lerp with the original; alpha unchanged.", bl_idnames=['CompositorNodePremulKey', 'CompositorNodeFilter', 'ShaderNodeMath', 'CompositorNodeSeparateColor', 'CompositorNodeCombineColor'], params={'Invert': 'invert=True (default False = AE default, dark lines on white: out = 1 - e)', 'Blend With Original': 'blend % (0..100), keyable'}, fidelity='~85%', notes="Line strength = the Filter node's raw Sobel response (AE's scale not public); kernel='prewitt' | 'kirsch' | 'laplace' too.")
_update('ae', 'Roughen Edges', route='kit', kit='fx.roughen_edges(border=8, sharpness=1, scale=100, complexity=2, evolution=0, influence=1, offset=(0, 0))', blender='stylefx comp effect: alpha eroded by border / 2 (CompositorNodeDilateErode Distance) -> displaced by two fBM noises (ShaderNodeTexNoise 4D, amplitude border / 2) in CompositorNodeDisplace -> CompositorNodeBlur (sigma = 0.6 / sharpness) -> min with the original alpha.', bl_idnames=['CompositorNodePremulKey', 'CompositorNodeDilateErode', 'CompositorNodeDisplace', 'ShaderNodeTexNoise', 'CompositorNodeImageCoordinates', 'ShaderNodeSeparateXYZ', 'ShaderNodeCombineXYZ', 'CompositorNodeBlur', 'ShaderNodeValToRGB', 'ShaderNodeMath', 'CompositorNodeSeparateColor', 'CompositorNodeCombineColor'], params={'Border': 'border px (the edge lands 0..border px inside)', 'Edge Sharpness': 'sharpness: blur sigma = ROUGH_SOFT_PX (0.6) / sharpness (guess)', 'Scale': 'scale %: noise cell = scale * 0.4 px (guess)', 'Complexity': 'complexity (Detail = complexity - 1)', 'Evolution': 'evolution deg, keyable (W = deg / 360)', 'Fractal Influence': 'influence (Noise Roughness = 0.5 * influence)', 'Offset (Turbulence)': 'offset=(x, y) px', 'Edge Type': 'Cut only', 'Edge Color / Stretch Width or Height': 'not supported'}, fidelity='~80%', notes='Edge Type Cut only (no Rusty / Spiky colours); the edge is a displaced line, so no detached islands; constants are guesses.')
_update('ae', 'Simple Choker', route='kit', kit='fx.simple_choker(choke)', pending=False, blender="stylefx comp effect: CompositorNodeDilateErode Type 'Distance' (grey-scale disc min / max) on the alpha, Size = -floor(choke) and -floor(choke) - 1 mixed by the fraction; a grown rim takes the dilated premultiplied colour.", bl_idnames=['CompositorNodePremulKey', 'CompositorNodeDilateErode', 'ShaderNodeMath', 'CompositorNodeSeparateColor', 'CompositorNodeCombineColor'], params={'Choke Matte': 'choke px: > 0 shrinks, < 0 grows; fractions are sub-px; keyable', 'Gray Level Softness (Matte Choker)': 'not modelled (blur a group, or roughen_edges sharpness)'}, fidelity='~93%', notes='Soft edges keep their shape (grey-scale morphology). Tested: edges move by exactly choke px.')
_update('ae', 'Bevel Alpha', route='kit', kit="fx.bevel_alpha(thickness=2, angle=-60, color='white', intensity=0.4)", blender='stylefx comp effect: Gaussian of the alpha (calibrated CompositorNodeBlur) sampled at p -/+ sigma * light vector (two CompositorNodeTranslate) -> s = difference / 0.6827 -> highlight lerps to the light colour, shadow darkens; alpha unchanged.', bl_idnames=['CompositorNodeTranslate', 'CompositorNodeBlur', 'ShaderNodeCombineXYZ', 'ShaderNodeValToRGB', 'ShaderNodeMath', 'CompositorNodeSeparateColor', 'CompositorNodeCombineColor'], params={'Edge Thickness': 'thickness px (sigma = thickness * 1.0, guess)', 'Light Angle': 'angle deg, clockwise from up (-60 = upper left)', 'Light Color': 'color (static)', 'Light Intensity': 'intensity 0..1, keyable'}, fidelity='~82%', notes="Gaussian bevel profile (AE's own profile is not public); matches the numpy formula within 0.7 code values.")
_update('ae', 'Inner Shadow (Layer Style)', route='kit', kit="fx.inner_shadow(distance=5, angle=120, size=5, choke=0, color='black', opacity=75, blend_mode='multiply')", blender='stylefx comp effect: 1 - alpha -> CompositorNodeTranslate (away from the light) -> CompositorNodeDilateErode Distance (choke spread) -> calibrated CompositorNodeBlur -> k = m * opacity -> normal / multiply / screen blend of the colour inside the alpha.', bl_idnames=['CompositorNodeTranslate', 'CompositorNodeDilateErode', 'CompositorNodeBlur', 'ShaderNodeCombineXYZ', 'ShaderNodeValToRGB', 'ShaderNodeMath', 'CompositorNodeSeparateColor', 'CompositorNodeCombineColor'], custom_hint=None, params={'Distance': 'distance px', 'Angle': 'angle deg (counter-clockwise from +x, 120 = upper left)', 'Size': 'size px: sigma = size * (1 - choke / 100) * 0.5 (guess)', 'Choke': 'choke % (solid spread of round(choke / 100 * size) px)', 'Color': 'color (static)', 'Opacity': 'opacity %', 'Blend Mode': "blend_mode='normal' | 'multiply' | 'screen'", 'Inner Glow': "inner_shadow(0, 0, size, color=light colour, blend_mode='screen') (approx.)"}, fidelity='~92%', notes='Global Light, Contour and Noise not modelled. Defaults are the AE ones.')
_update('ae', 'Twirl', route='kit', kit='fx.twirl(angle=50, radius=px, center=(x, y))', blender='stylefx comp effect (Map UV warp): f = max(0, 1 - r / R)^2, phi = angle * f, source = c + R(-phi)(p - c); CompositorNodeMapUV bilinear.', bl_idnames=['CompositorNodeImageCoordinates', 'ShaderNodeSeparateXYZ', 'ShaderNodeCombineXYZ', 'ShaderNodeMath', 'CompositorNodeMapUV'], params={'Angle': 'angle deg (> 0 clockwise), keyable', 'Twirl Radius': 'radius px = % / 100 * max(layer W, H)', 'Twirl Center': 'center=(x, y) px'}, fidelity='~90%', notes='The (1 - r / R)^2 falloff is a guess for AE. Tested against the formula within 0.62 px.')
_update('ae', 'Offset', route='kit', kit='fx.offset(shift=(dx, dy), blend=0) or fx.offset(center_to=(x, y))', blender="stylefx comp effect: CompositorNodeTranslate (Extension X / Y 'Repeat', bilinear) -> lerp with the original by blend.", bl_idnames=['CompositorNodeTranslate', 'ShaderNodeMath', 'CompositorNodeSeparateColor', 'CompositorNodeCombineColor'], params={'Shift Center To': 'center_to=(x, y) (shift = point - frame centre) or shift=(dx, dy) px; keyable shift_x / shift_y', 'Blend With Original': 'blend % (0..100)'}, fidelity='~99%', notes='Wraps at the frame size, not the layer rect.')
_update('ae', 'Camera Lens Blur', route='kit', kit='fx.lens_blur(radius=5, blades=6, rotation=0, roundness=0, map=None, map_invert=False)', blender='stylefx comp effect: CompositorNodeBokehBlur (Size = radius px, measured kernel radius) with a CompositorNodeBokehImage iris; blur map: the Size socket is linked to radius * luma(map) (true variable-size blur).', bl_idnames=['CompositorNodeBokehBlur', 'CompositorNodeBokehImage', 'CompositorNodeImage', 'CompositorNodeScale', 'ShaderNodeMath', 'CompositorNodeSeparateColor', 'CompositorNodeCombineColor'], params={'Blur Radius': 'radius px (Bokeh Blur Size = kernel radius, measured)', 'Iris Shape': 'blades (3 Triangle ... 10 Decagon)', 'Iris Rotation': 'rotation deg', 'Iris Roundness': 'roundness %', 'Blur Map': 'map = image name / PNG path / numpy array (luma x radius)', 'Invert Blur Map': 'map_invert=True', 'Specular Brightness/Threshold': 'not modelled: boost highlights before the blur'}, fidelity='~88%', notes="Highlight bloom ('Specular'), Diffraction Fringe and Blur Focal Distance are not modelled; a layer as the map must be rendered to a PNG first.")
_update('resolve', 'Tilt-Shift Blur', route='kit', kit='fx.tilt_shift(center=(x, y), angle=0, size=px, falloff=px, max_blur=12, blades=8, roundness=100)', blender='stylefx comp effect: per-pixel radius = max_blur * clamp((|distance to the focus line| - size / 2) / falloff) linked into the Size of one CompositorNodeBokehBlur (variable size); the band stays untouched.', bl_idnames=['CompositorNodeImageCoordinates', 'ShaderNodeSeparateXYZ', 'ShaderNodeCombineXYZ', 'ShaderNodeMath', 'CompositorNodeBokehBlur', 'CompositorNodeBokehImage'], params={'Focus position': 'center=(x, y) px', 'Angle': 'angle deg clockwise from horizontal', 'Focus area size': 'size px (sharp band height)', 'Falloff / Depth of field': 'falloff px (band edge -> full blur, linear)', 'Max blur / Strength': 'max_blur px (keyable)'}, fidelity='~88%', notes="Linear falloff (Resolve's curve is not public); bokeh shape via blades / roundness.")
_update('resolve', 'Lens Blur', route='kit', kit='fx.lens_blur(radius, blades=6, rotation=0, roundness=0)', blender='stylefx lens_blur: CompositorNodeBokehBlur + CompositorNodeBokehImage.', bl_idnames=['CompositorNodeBokehBlur', 'CompositorNodeBokehImage'], params={'Radius / Size': 'radius px', 'Iris': 'blades, rotation deg, roundness %'}, fidelity='~85%', notes='Same effect as AE Camera Lens Blur.')
_update('resolve', 'Edge Detect', route='kit', kit="fx.find_edges(invert=True, kernel='sobel' | 'prewitt' | 'kirsch')", blender='stylefx find_edges with invert=True (bright edges on black).', bl_idnames=['CompositorNodePremulKey', 'CompositorNodeFilter', 'ShaderNodeMath', 'CompositorNodeSeparateColor', 'CompositorNodeCombineColor'], params={'Filter type': "kernel='sobel' | 'prewitt' | 'kirsch'", 'Blend': 'blend %'}, fidelity='~85%', notes='')

# Wave 6: pathops (shape-layer path operators) and anim (loopIn, shake, parent).
_update('ae', 'Offset Paths', route='kit', kit="shape.path_layer(name, pathops.offset_path(d, amount, join='miter' | 'round' | 'bevel', miter_limit=4.0, fill_rule='nonzero'), ...)", blender='Python vector offset of the SVG path data before shape.path_layer bakes it (Clipper-style: raw offset, split at self-intersections, keep the positive-winding boundary). The baked path layer has no live geometry, so this is geometry before the bake, not a node.', params={'Amount': 'amount px (> 0 grows, < 0 shrinks; holes shrink when the shape grows via fill_rule)', 'Line Join': "join='miter' | 'round' | 'bevel'", 'Miter Limit': 'miter_limit (SVG ratio; sharper corners fall back to bevel)', 'Copies / Copy Offset': 'loop: concatenate offset_path(d, amount + k * copy_offset) for k in range(copies)'}, fidelity='~96%', notes="Each closed contour offset on its own (like AE). Open subpaths become the closed outline at |amount| (round caps for 'round', flat otherwise; follows Illustrator, AE undocumented). Result is a polyline (round joins within 0.005 px). Animated Amount: pathops.path_frames(name, lambda f: pathops.offset_path(d, a(f)), (first, last), ...).")
_update('ae', 'Round Corners', route='kit', kit='shape.path_layer(name, pathops.round_corners(d, radius), ...)', blender='Python rewrite of the SVG path data: each line-line corner becomes an SVG arc A r r, then shape.path_layer.', params={'Radius': 'radius px (clamped to half a shared segment, the radius shrinks to fit, as in AE)'}, fidelity='~96%', notes='Curved segments and corners next to them are left as they are. Animated Radius: pathops.path_frames.')
_update('ae', 'Zig Zag', route='kit', kit='shape.path_layer(name, pathops.zig_zag(d, size, ridges, smooth=False), ...)', blender='Python: ridges points per segment (equal arc length), all points pushed alternately +-size along the normal; Smooth = Catmull-Rom cubics; then shape.path_layer.', params={'Size': 'size px (each point moves size; peak to valley 2 * size: a guess)', 'Ridges per segment': 'ridges', 'Points': 'Corner -> smooth=False; Smooth -> smooth=True', 'Size Absolute / Relative': 'absolute only'}, fidelity='~92%', notes='Vertices alternate too (normal = bisector at a corner). Animated Size: pathops.path_frames.')
_update('ae', 'Wiggle Paths', route='kit', kit='pathops.wiggle_path(d, size, detail, frame, fps=None, wiggles_per_second=2, seed=0, smooth=False, correlation=0.5, temporal_phase=0, spatial_phase=0); animated: pathops.wiggle_path_frames(name, d, (first, last), size, detail, wiggles_per_second=, seed=, ..., fill=, stroke=, z=)', blender='Python 2D gradient noise on subdivided path points, one baked shape.path_layer per frame shown with core.show (wiggle_path_frames). Exact AA of the path layer; one bake per frame.', params={'Size': 'size px (per-axis offset within +-size, typical peak 0.7 * size; a function of the frame = keyed Size)', 'Detail': 'detail (extra points per segment)', 'Points': 'Corner -> smooth=False; Smooth -> smooth=True', 'Wiggles/Second': 'wiggles_per_second (one noise cell per wiggle)', 'Correlation': 'correlation = percent / 100', 'Temporal Phase / Spatial Phase': 'degrees (360 = one noise cell)', 'Random Seed': 'seed'}, fidelity='~88%', notes="Noise differs from AE's (size, speed, correlation look the same). step=2 animates on twos; group=True wraps the frame layers in one core.group.")
_update('ae', "loopIn('cycle')", route='kit', kit="anim.loop(target, prop, mode=None, before='repeat' | 'offset' | 'pingpong', before_count=None)", params={'type': "cycle -> before='repeat'; offset -> 'offset'; pingpong -> 'pingpong' (Cycles Before Mode)", 'numKeyframes': "restrict with the modifier's frame range by hand, or key only those keys", 'loopIn + loopOut': 'anim.loop(target, prop, mode=<after>, before=<before>) on one Cycles modifier'}, fidelity='~99%', notes="before_count = plays before the first key including the first (None = forever). loop_info reports 'before' / 'before_count'.")
_update('ae', 'Parenting', route='kit', kit='anim.parent(child, parent_obj, frame=None, anchor=None); anim.parent_of(child); anim.parent(child, None) detaches', blender='Native object parenting (obj.parent + matrix_parent_inverse = keep transform at `frame`): parent object -> child.xform (anim.rig pivot) -> child.', params={'Parent pick-whip': 'anim.parent(child, parent) (keep transform at the current frame, like pick-whip without Shift)', 'Null Object': 'any empty (bpy object) as parent_obj, or a transparent layer', 'Shift + pick-whip (jump to parent)': "not built in: key the child's position to the parent's anchor"}, fidelity='~98%', notes="Child follows the parent's whole world transform (anim.key_* pivot, core.key_position, groups, parallax); its own anim.key_* keep working (in frame px of the parent's pose at the parenting frame). A grouped child needs a parent inside the same group; call core.group / anim.parallax on the child before parent. Opacity / visibility are not inherited (as in AE).")
_update('fusion', 'Shake', route='kit', kit='anim.shake(target, amplitude_px, rotation_deg=0, frequency=2, seed=0, frames=None, octaves=1, amp_mult=0.5)', params={'Minimum / Maximum (Center)': 'amplitude_px = (Maximum - Minimum) / 2 * frame width (number or (ax, ay))', 'Minimum / Maximum (Angle)': 'rotation_deg = (Maximum - Minimum) / 2', 'Smoothness': 'frequency = fps / Smoothness swings per second (a guess)', 'Random Seed': 'seed (rotation uses seed + 0.5)', 'Range centre': '(Maximum + Minimum) / 2 - 0.5 -> a key_position move', 'Lock X and Y': 'not supported'}, fidelity='~88%', notes="Built on anim.wiggle: F-curve Noise modifiers on the rig pivot's x, y location and rotation (strength 3 * amp, scale 1.5 * fps / frequency).")

# Curves preset library (curves.py).
_update('ae', 'Easy Ease', route='kit', kit="anim.ease(target, prop, keys, curve='easy-ease')", params={'Easy Ease (both)': "curve='easy-ease'", 'Easy Ease In (Shift+F9)': "curve='easy-ease-in' on the preceding key", 'Easy Ease Out (Ctrl+Shift+F9)': "curve='easy-ease-out' on the selected key", 'Graph Editor speed / influence': 'curves.ae_ease(out_influence, in_influence, out_speed, in_speed, value_delta, duration_frames, fps)'})
_update('ae', 'Inertial bounce / overshoot', route='kit', kit="anim.ease(target, prop, keys, curve='elastic-out') for editable oscillation; easing.key(target, prop, frames, fn) for the exact expression", params={'amp / freq / decay': 'Native elastic uses amplitude in property units and period = fps / frequency_hz in frames. Copy the expression into fn for exact decay.'}, notes='Native elastic oscillates within a keyed segment. AE expressions can derive amplitude from incoming velocity and continue beyond the last key. The fidelity estimate applies to the baked expression.')

# Wave-4 anim APIs wrap these native mechanisms already: the expression rows become one kit call.
_update('ae', 'wiggle(freq, amp)', route='kit', kit='anim.wiggle(target, prop, amplitude, frequency, seed=, octaves=, amp_mult=)')
_update('ae', "loopOut('cycle')", route='kit', kit="anim.loop(target, prop, mode='repeat' | 'pingpong' | 'offset')")
_update('ae', 'posterizeTime(fps)', route='kit', kit='motionfx.posterize_time(L, fps, offset=None)')


# The wave-4 APIs these rows waited for exist now: no row is pending any more.
for _e_ in ENTRIES:
    _e_['pending'] = False
    if _e_['kit']:
        _e_['kit'] = _e_['kit'].replace(' (pending)', '')


# ===================================================================================================== helpers

def find(name, source=None):
    """Entries whose name or an alias equals `name` (case-insensitive), optionally of one source."""
    key = name.strip().lower()
    return [e for e in ENTRIES if (source is None or e['source'] == source)
            and (e['name'].lower() == key or key in (a.lower() for a in e['aliases']))]


def counts():
    """{'by_source': {src: n}, 'by_route': {route: n}, 'by_source_route': {(src, route): n}, 'by_priority': {p: n}}."""
    out = {'by_source': {}, 'by_route': {}, 'by_source_route': {}, 'by_priority': {}}
    for e in ENTRIES:
        out['by_source'][e['source']] = out['by_source'].get(e['source'], 0) + 1
        out['by_route'][e['route']] = out['by_route'].get(e['route'], 0) + 1
        k = f"{e['source']}/{e['route']}"
        out['by_source_route'][k] = out['by_source_route'].get(k, 0) + 1
        out['by_priority'][e['priority']] = out['by_priority'].get(e['priority'], 0) + 1
    return out


_SRC_TITLE = {'ae': 'After Effects', 'fusion': 'Fusion', 'resolve': 'DaVinci Resolve OpenFX'}
_ROUTE_ZH = {'native': '原生', 'kit': '工具包', 'custom': '自写'}


def _cell(s):
    return str(s).replace('|', '\\|').replace('\n', ' ')


def markdown(source=None, params=True):
    """The per-category tables of docs/translate.md (Chinese headers), generated from ENTRIES.

    One `###` table per (source, category), rows sorted by priority then name. `params=True` adds a details list for the
    priority-1 rows (every parameter mapping)."""
    lines = []
    for src in SOURCES:
        if source and src != source:
            continue
        rows = [e for e in ENTRIES if e['source'] == src]
        if not rows:
            continue
        lines.append(f"## {_SRC_TITLE[src]}")
        lines.append('')
        cats = []
        for e in rows:
            if e['category'] not in cats:
                cats.append(e['category'])
        for cat in cats:
            lines.append(f"### {cat}")
            lines.append('')
            lines.append('| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |')
            lines.append('|---|---|---|---|---|---|---|---|')
            for e in sorted((e for e in rows if e['category'] == cat), key=lambda e: (e['priority'], e['name'].lower())):
                route = _ROUTE_ZH[e['route']] + (' (待定)' if e['pending'] else '')
                blender = e['blender'] if e['priority'] == 1 or len(e['blender']) < 160 else e['blender'][:157] + '...'
                note = e['notes'] or (e['custom_hint'] or '')
                if e['route'] == 'custom' and e['custom_hint'] and e['notes']:
                    note = e['notes'] + ' 做法：' + e['custom_hint']
                fid = e['fidelity'] + ('' if e['fidelity_basis'] == 'estimate' else ' (实测)')
                lines.append(f"| {e['priority']} | {_cell(e['name'])} | {_cell(', '.join(e['aliases']))} | {route} | "
                             f"{_cell(blender)} | {_cell(e['kit'] or '')} | {fid} | {_cell(note)} |")
            lines.append('')
            for e in rows:
                if e['category'] == cat and e['recipe']:
                    lines.extend([f"**{e['name']}**", ''])
                    lines.extend(f'{i}. {step}' for i, step in enumerate(e['recipe'], 1))
                    lines.append('')
            if params:
                for e in sorted((e for e in rows if e['category'] == cat and e['priority'] == 1 and e['params']),
                                key=lambda e: e['name'].lower()):
                    lines.append(f"**{_cell(e['name'])} 参数对照**")
                    lines.append('')
                    for k, v in e['params'].items():
                        lines.append(f"- `{k}`: {v}")
                    lines.append('')
    return '\n'.join(lines).rstrip() + '\n'


def write_doc(path=None, intro_path=None):
    """Regenerate docs/translate.md: the hand-written part above the marker line is kept, the tables below are rebuilt."""
    from pathlib import Path
    p = Path(path) if path else Path(__file__).resolve().parents[2] / 'docs' / 'translate.md'
    marker = '<!-- 以下由 translate_data.markdown() 生成，不要手改 -->'
    head = p.read_text(encoding='utf-8').split(marker)[0].rstrip() + '\n\n' if p.exists() else ''
    p.write_text(head + marker + '\n\n' + markdown(), encoding='utf-8', newline='\n')
    return p

# Dissolve layer (dissolvefx.py).
A(_e('ae', 'Transition', 'Dissolve (texture threshold)', 'kit',
     'Map UV samples each texture independently. Smoothstep the signed threshold distance, multiply premultiplied RGBA.',
     'fx.dissolve(...) / dissolvefx.dissolve_layer(...)',
     aliases=['Dissolve', '溶解', 'Turbulent Displace + Threshold', 'Textured Linear Wipe', 'CC Image Wipe with noise',
              'dissolve shader', 'Unity dissolve shader', 'Unreal dissolve material', 'burn dissolve', '烧纸', '水墨溶解', '能量消散'],
     nodes=['CompositorNodeMapUV', 'ShaderNodeMath'], priority=1, fidelity='~95%',
     params={'Threshold Level / _DissolveThreshold / Cutoff': 'threshold (8-bit levels / 255)',
             'Turbulent Displace Amount / Size': 'disturb_strength in UV units / disturb_scale (inverse feature size)',
             'Linear Wipe Feather / EdgeSharp': 'sharpness; grey transition width = 0.44 / max(1, sharpness)',
             'EdgeWidth / EdgeColor': 'rim_width in grey levels 0..1 / rim_color',
             'DissolveTex ST': 'dissolve_scale, dissolve_offset (v up)',
             'Disturb/Flow map strength': 'disturb_strength=(u, v), sampled from RG minus 0.5'},
     notes='Estimated from the game threshold formula; AE feather depends on the local texture slope. See Gradient Wipe '
           'for AE completion. sRGB decoding changes coverage compared with raw Non-Color samples.'))


# Search terms used in reference breakdowns. Recipes keep the route of their components.
for _name, _aliases in {
    'Colorama': ['Gradient Map'], 'CC Toner': ['Tritone'], 'Glow': ['Bloom'],
    'Advanced Lightning': ['Lightning'], 'Strobe Light': ['Flicker'],
    'Lens Flare': ['LensFlare', 'Optical Flare', 'Lens Flare (3D light)'],
}.items():
    find(_name, 'ae')[0]['aliases'].extend(_aliases)

for _flare in find('Lens Flare'):
    _flare['notes'] += (' For a moving 3D light, build the source and camera in layer3d.scene_layer. '
                       'Project the source into frame pixels at each key and drive fx.lens_flare center_x and center_y.')

_update('ae', 'Strobe Light', kit='core.key_table(layer, "opacity", {frame: value}) / core.show')

A(_e('ae', 'Animation', 'Camera Shake', 'kit', 'Apply position and rotation noise to a rigged group.',
     'anim.shake(target, amplitude_px, rotation_deg=0, frequency=2, seed=0) / anim.wiggle',
     aliases=['摄像机抖动']))
A(_e('ae', 'Distort', 'Band Tear', 'kit', 'Offset selected bands on the measured frames.',
     'fx.band_tear(frame_table=rows)', aliases=['Glitch', 'Slice', '切片错位']))
A(_e('ae', 'Distort', 'Pixel Sort', 'kit', 'Rank nontransparent pixels by luminance inside each row.',
     'fx.pixel_sort(low=0, high=1)', aliases=['像素排序']))
A(_e('ae', 'Distort', 'Pixel Stretch', 'kit', 'Sweep a row-dependent trail across the image.',
     'fx.pixel_stretch(progress=0.5, stretch=0.6)', aliases=['Stretch', '像素拉伸']))
A(_e('ae', 'Time', 'Datamosh', 'custom', 'Propagate stale image blocks with motion from subsequent frames.',
     aliases=['数据抹除'], priority=3, custom_hint='Decode consecutive frames, estimate block motion, then warp the '
     'last retained image recursively until the next reset. Import the baked sequence with sequence.sequence_layer.'))
A(_e('ae', 'Material', 'Iridescent / Holographic', 'native', 'Render a lit thin-film surface at the measured angles.',
     aliases=['Iridescent', 'Holographic', '虹彩'], priority=3, nodes=['ShaderNodeBsdfPrincipled'], notes='Set thin-film thickness and IOR on a '
     'Principled material. Animate the view or light and composite the RGBA sequence over the art.'))

find('Dissolve shader', 'ae')[0]['recipe'] = [
    'Before the reveal, add fx.dissolve(texture, mask=mask, disturb=flow) with measured sharpness, rim_width and rim_color.',
    'Across the transition, use fx.Handle.key on threshold. The mask multiplies threshold coverage from the dissolve texture.',
    'During edge breakup, key rim_intensity and disturb_strength_u/v on the same handle for rim light and UV disturbance.',
]
A(_e('ae', 'Technique', 'Luma-mask reveal / ink reveal', 'kit', 'Use ink luminance to order the reveal.',
     'core.image_layer + wipes.gradient_wipe_layer', aliases=['Luma-mask reveal', 'Ink reveal', '墨迹显现'], recipe=[
         'Before the reveal, load the measured luma map with core.image_layer.',
         'At onset, apply wipes.gradient_wipe_layer(target, map_layer, completion=100).',
         'Over the reveal, use the returned fx.Handle.key to reduce completion to 0 at the last exposed frame.']))
A(_e('ae', 'Technique', 'Positive/negative flip', 'kit', 'Switch inversion on exact frame boundaries.',
     'fx.add + fx.invert', aliases=['Negative flash', '正负片切换'], recipe=[
         'Before the flash, attach fx.invert(0) with fx.add and key amount to 0.',
         'At the flash frame, key amount to 1 with fx.Handle.key using constant interpolation.',
         'On the first normal frame, key amount back to 0.']))
A(_e('ae', 'Technique', 'Glitch block deletion', 'kit', 'Cut rectangular holes in the affected layer.',
     'mask.add_mask', aliases=['块状缺失'], recipe=[
         'Before playback, create one subtractive mask.add_mask(layer, "rect", rect=rect, mode="subtract") per measured rectangle.',
         'Use the returned handle’s key_opacity to set 0 before each run, 1 on the first deleted frame, and 0 on the first restored frame. Repeat for each run in the frame table.']))
A(_e('ae', 'Technique', 'Dolly zoom (vertigo)', 'kit', 'Hold the subject size while the background grows faster.',
     'layer3d.camera_dolly_zoom + layer3d.scene_layer', aliases=['Dolly zoom', 'Vertigo', '滑动变焦'], recipe=[
         'At setup, measure subject distance and focal length at the first frame. Keep the target on the subject.',
         'Use layer3d.camera_dolly_zoom(frames, distances, target=subject, lens=f0) with increasing distances. '
         'Focal length grows in proportion to distance over those frames.',
         'Pass the returned camera to layer3d.scene_layer for the full move. Verify stable subject width and growing background landmarks.']))
A(_e('ae', 'Technique', '3D layer over 2D', 'kit', 'Composite a perspective RGBA pass over the graphic plate.',
     'core.image_layer + layer3d.scene_layer (or gltf.gltf_layer for an imported scene)',
     aliases=['三维叠二维', 'Water', 'Water Surface', 'Glass', 'Refraction', 'Glass/Refraction',
              'Volume', 'Fog', 'Cloud', 'Volume/Fog/Cloud', 'Depth of Field'],
     params={'Water': 'Use build="water_surface". Match wave_scale and wind, then set ripple center and start for a contact ripple.',
             'Glass/Refraction': 'Use build="glass_panel" with the background image in params. Match thickness, tilt and ior to the displacement behind the pane.',
             'Volume/Fog/Cloud': 'Use build="volume_cloud". Set anchors in depth, radius in pixels and density from the observed falloff.',
             'Depth of Field': 'Set camera focus_distance in rect-local pixels and f_stop. Key focus_distance over a rack focus.'},
     recipe=[
         'At setup, place the 2D plate with core.image_layer and measure its registration points.',
         'For the active range, call layer3d.scene_layer(name, rect, build, frames=frames, camera=camera, z=z) above the plate. '
         'Use gltf.gltf_layer for an imported model scene.',
         'At focus and lighting changes, compare occlusion, depth of field and highlights against the same reference frames.']))


# ---------------------------------------------------------------- AE basics batch 1 (2026-12-11)

# pathops
A(_e('ae', 'Shape operators', 'Path keyframes (shape morph)', 'kit',
     "Python on the SVG path data: both key shapes flattened onto one arc-length parameter (every point of both kept, so "
     "corners stay sharp), start point and direction of the second picked by the smallest total squared move (128 start "
     "points x 2 directions for closed paths); the in-between shape at the eased progress (curves.value) is baked as one "
     "shape.path_layer per frame, shown with core.show. Extra subpaths shrink to / grow from the centre of their outline.",
     "pathops.morph_path(d_a, d_b, t, points=None, align=True); animated: pathops.morph_path_frames(name, [(frame, d), ...], "
     "frames=None, curve='linear' | 'ease-in-out' | [one per segment], fill=, stroke=, z=)",
     aliases=['路径关键帧', '路径变形', '形状变形', 'Shape Morph', 'Mask Path keyframes'], priority=1, fidelity='~85%',
     params={'Path keyframes': 'keys=[(frame, d), ...] (SVG path data, px)',
             'Keyframe easing': "curve= any kit curve name, or a list with one per segment; Hold = curve='step'",
             'First Vertex': 'align=True picks the start / direction automatically; align=False keeps each path\'s own start',
             'Vertex count': 'points=None keeps every vertex of both shapes; points=N resamples both to N'},
     notes="t = 0 / 1 give the key shapes unchanged; in-between shapes are polylines within 0.05 px. Subpaths pair in "
           "order. One bake per frame (step=2 animates on twos). Use the frame layers as a track matte for an animated "
           "free-form mask."))
# audio
A(_e('ae', 'Keyframe Assistant', 'Convert Audio to Keyframes', 'kit',
     "Blender's own Graph Editor > Channel > Sound to Samples (bpy.ops.graph.sound_to_samples, audaspace peak envelope, run "
     "headless on a throwaway scene), read at the end of each frame and keyed LINEAR on any property; or numpy RMS / peak over "
     "each frame. Smoothing = F-curve modifier SMOOTH (editable in the Graph Editor).",
     "audio.key_amplitude(target, prop, wav, scale=, offset=, channel='both' | 'left' | 'right', method='native' | 'rms' | "
     "'peak', smooth=0); values only: audio.amplitude(wav, fps)",
     aliases=['将音频转换为关键帧', '音频转关键帧', 'Audio Amplitude', '音频振幅'],
     nodes=['FModifier:SMOOTH'], fidelity='~85%',
     params={'Left Channel / Right Channel / Both Channels': "channel='left' / 'right' / 'both' ((L + R) / 2)",
             'Audio Amplitude null + expression link': 'key the target property directly; scale / offset map the level',
             'smooth() on the sliders': 'smooth=n frames (F-curve modifier SMOOTH)'},
     notes="native = peak envelope (attack 5 ms, release 0.2 s; ~0.95 A on a sine, falls off after the sound stops); "
           "method='rms' drops to 0 in a silent frame like AE's per-frame value. AE's slider scale is not matched."))

# distort
_update('ae', 'Polar Coordinates', route='kit',
        blender=_D_TXT + " Map UV; the angle from a Math Arctan2 node; the ring is the ellipse inscribed in the layer rect.",
        kit="fx.polar_coordinates(interpolation=100, conversion='rect_to_polar', source=None)", nodes=_DUV, fidelity='~90%',
        params={'Interpolation': 'interpolation % (keyable; moves the sampling position as AE does; AE default 0, kit default 100)',
                'Type of Conversion': "conversion='rect_to_polar' | 'polar_to_rect'",
                'Layer bounds': 'source=(x, y, w, h) for a layer smaller than the frame (default: the frame)'},
        notes="Top edge -> centre, seam at 12 o'clock, clockwise, ellipse on a non-square layer: guesses for AE. Both directions "
              "and keyed interpolation within 0.62 px of the formula; polar_to_rect undoes rect_to_polar (tests/distortfx).")
# distort
_update('ae', 'Mirror', route='kit', blender=_D_TXT + " Map UV: the far side of the line samples its reflection.",
        kit='fx.mirror(center=(x, y), angle=0)', nodes=_DUV, fidelity='~98%',
        params={'Reflection Center': 'center px', 'Reflection Angle': 'angle deg (0 = left onto right, 90 = top onto bottom)'},
        notes='The kept side is exactly unchanged; no seam on the line (tests/distortfx).')
# distort
_update('ae', 'Ripple', route='kit',
        blender=_D_TXT + " Map UV, radial push; time from the native Scene Time node (no keys needed).",
        kit='fx.ripple(center=(x, y), radius=200, width=30, height=4, speed=1, phase=0)',
        nodes=_DUV + ('CompositorNodeSceneTime',), fidelity='~85%',
        params={'Center of Ripple': 'center px', 'Radius': 'radius px (~ AE value / 100 * max(layer W, H), a guess)',
                'Wave Width': 'width px', 'Wave Height': 'height px (AE units are not px; start at 2..6 and tune by eye)',
                'Wave Speed': 'speed cycles / s (Scene Time)', 'Ripple Phase': 'phase deg',
                'Type of Conversion': 'Symmetric (radial) only; Asymmetric not supported', 'Pinning': 'not supported'},
        notes='Envelope smoothstep(0, width, r) * (1 - (r / radius)^2)^2 is a guess; outside the radius exactly unchanged.')
# distort
_update('ae', 'Spherize', route='kit',
        blender=_D_TXT + " Map UV with the hemisphere map rho_s = asin(rho) * 2 / pi (Math Arcsine).",
        kit='fx.spherize(center=(x, y), radius=100, amount=100)', nodes=_DUV, fidelity='~90%',
        params={'Radius': 'radius px', 'Center of Sphere': 'center px',
                'Amount (Photoshop; AE has none)': 'amount -100..100 (100 = AE Spherize, < 0 pinch; keyable through 0)'},
        notes="Outside the radius exactly unchanged; the centre and the rim stay. AE's exact curve is not public.")
# distort
_update('ae', 'Magnify', route='kit',
        blender=_D_TXT + " Map UV (scaled about the centre), mixed over the layer per channel by a circle / square mask with "
                         "a soft edge.",
        kit="fx.magnify(shape='circle', center=(x, y), magnification=200, size=100, feather=0, opacity=100)",
        nodes=_DUV + ('CompositorNodeSeparateColor', 'CompositorNodeCombineColor'), fidelity='~92%',
        params={'Shape': "shape='circle' | 'square'", 'Center': 'center px', 'Magnification': 'magnification %',
                'Size': 'size px (radius / half the side)', 'Feather': 'feather px (inward from size)', 'Opacity': 'opacity %',
                'Link': 'not supported (key size / feather yourself)', 'Scaling': 'Standard (bilinear) only',
                'Blending Mode': 'not supported (Normal; use a duplicate layer with blend=)', 'Resize Layer': 'not supported'},
        notes='Outside the shape exactly unchanged (tests/distortfx).')
# stylize
_update('ae', 'Motion Tile', route='kit',
        kit="fx.motion_tile(center=None, tile_width=100, tile_height=100, output_width=100, output_height=100, mirror_edges=False, phase=0, horizontal_phase_shift=False, box=None)",
        blender="stylefx comp effect, one CompositorNodeMapUV warp (bilinear): the box (default the frame; AE: the layer) is scaled into a tile of tile_width % x tile_height % of it round center and repeated (Math Fract) or mirrored (Math Ping-Pong); every other column (row with horizontal_phase_shift) slides by fmod(phase / 360, 1) of a tile; outside the output area (output %, centred on the box) transparent (Map UV UV.z mask).",
        nodes=['CompositorNodeImageCoordinates', 'ShaderNodeSeparateXYZ', 'ShaderNodeMath', 'ShaderNodeCombineXYZ', 'CompositorNodeMapUV'],
        fidelity='~95%',
        params={'Tile Center': 'center=(x, y) px (keyable center_x / center_y; key it for slides and whip pans)',
                'Tile Width / Tile Height': 'tile_width / tile_height % of the box (0..100), keyable',
                'Output Width / Output Height': 'output_width / output_height % of the box, centred on it, keyable',
                'Mirror Edges': 'mirror_edges=True (static)',
                'Phase': 'phase deg (360 = one tile; every other column), keyable',
                'Horizontal Phase Shift': 'horizontal_phase_shift=True (static: rows instead of columns)'},
        notes="Phase and output-area semantics follow Skia's open-source Lottie MotionTileEffect. box=(x, y, w, h) gives a layer smaller "
              "than the frame its bounds (default the frame). The comp stage works on the frame: output > 100 % fills around the layer up "
              "to the frame edge, not beyond; for a larger canvas use comp.precomp(..., size=, mode='render') and move that layer (tested). "
              "Tested against the formula within 0.5 px.")
# stylize
_update('ae', 'CC Kaleida', route='kit',
        kit="fx.kaleida(center=None, size=100, mirroring='flower' | 'starlish' | 'square' | 'diamond' | 'wheel' | 'mirror', rotation=0, edge='clip')",
        blender="stylefx comp effect, one CompositorNodeMapUV warp (bilinear): p - center is folded by the pattern's mirrors (Math Ping-Pong / Round / Arctan2 / Maximum / Minimum; reflection groups p3m1, p6m, p4m, pmm and a 12-wedge wheel) into one base cell f; source = center + R(-rotation) f.",
        nodes=['CompositorNodeImageCoordinates', 'ShaderNodeSeparateXYZ', 'ShaderNodeMath', 'ShaderNodeCombineXYZ', 'CompositorNodeMapUV'],
        fidelity='~70%',
        params={'Center': 'center=(x, y) px (keyable center_x / center_y)',
                'Size': 'size px: side of the mirror triangle / square (wheel: ring width), keyable',
                'Mirroring': "mirroring (static): 'flower' (default), 'starlish', 'square', 'diamond', 'wheel', 'mirror'",
                'Rotation': 'rotation deg, clockwise, keyable',
                'Floating Center': 'not modelled'},
        notes="Look-alike: CC Kaleida's style geometry is not published and its menu has more styles; the six patterns are exact "
              "reflection groups named by their look. At rotation 0 the base cell shows the picture itself. Tested against a numpy "
              "fold within 0.62 px.")
# stylize
_update('ae', 'Emboss', route='kit', kit='fx.emboss(direction=45, relief=1, contrast=100, blend=0)',
        blender='stylefx comp effect: height = Rec.709 luma of the premultiplied colour; two CompositorNodeTranslate (bilinear, Extend) read it relief px toward and away from the light; grey = clamp(0.5 + 0.5 * contrast / 100 * difference); lerp with the original by blend; alpha unchanged.',
        nodes=['CompositorNodeTranslate', 'ShaderNodeMath', 'CompositorNodeSeparateColor', 'CompositorNodeCombineColor'],
        fidelity='~85%',
        params={'Direction': 'direction deg, clockwise from up (45 = upper right), keyable',
                'Relief': 'relief px (a hard edge gives a lit band about 2 * relief px wide), keyable',
                'Contrast': 'contrast %, keyable',
                'Blend With Original': 'blend %, keyable'},
        notes='EMBOSS_GAIN = 0.5 is a guess (a full black-white step is pure white / black at Contrast 100). Color Emboss is not a '
              'separate mode: fx.emboss(..., blend=40..60) keeps the colours under the relief. Tested against numpy within 0.5 code values.')
# grade
_update('ae', 'Exposure', route='kit', blender="Kit module gradefx (docs/reference/effects_2d/gradefx.md): straight colour -> Convert Colorspace sRGB -> Linear Rec.709 -> CompositorNodeExposure (x 2^stops) -> Math (max(x + offset, 0) ^ (1 / gamma)) -> back to sRGB, clamped; the same linear-light path as fx.lumetri(exposure=). bypass_linear=1 runs the steps on the code values.", kit='fx.exposure(exposure=0, offset=0, gamma=1, bypass_linear=0)  # gradefx', nodes=['CompositorNodeConvertColorSpace', 'CompositorNodeExposure', 'ShaderNodeMath', 'CompositorNodeSeparateColor', 'CompositorNodeCombineColor', 'CompositorNodePremulKey'], fidelity='~95%', params={'Channels': 'Master only (Individual Channels not covered)', 'Exposure': 'exposure (stops; linear light x 2^stops)', 'Offset': 'offset (added in linear light)', 'Gamma Correction': 'gamma (x ^ (1 / gamma), > 1 brightens)', 'Bypass Linear Light Conversion': 'bypass_linear=1 (static)'}, notes='Exposure exact in linear light (0.6 code values vs the sRGB formulas); the order exposure -> offset -> gamma and the gamma direction are estimates.')
# grade
_update('ae', 'Leave Color', route='kit', blender="Kit module gradefx (docs/reference/effects_2d/gradefx.md): distance to the colour to leave (RGB: Euclidean / sqrt 3; Hue: 2 x circular HSL hue distance), keep = clamp((tolerance + softness - d) / softness), lerp to Rec.709 grey by amount x (1 - keep). RGB node for the colour, Separate Color (RGB / HSL), Math.", kit="fx.leave_color(color, amount=100, tolerance=15, edge_softness=0, match='rgb')  # gradefx", nodes=['CompositorNodeRGB', 'CompositorNodeSeparateColor', 'CompositorNodeCombineColor', 'ShaderNodeMath', 'CompositorNodePremulKey'], fidelity='~90%', params={'Amount to Decolor': 'amount (percent; AE starts at 0, kit default 100)', 'Color To Leave': 'color (static)', 'Tolerance': 'tolerance (percent; 100 = keep every colour)', 'Edge Softness': 'edge_softness (percent; linear ramp beyond the tolerance)', 'Match Colors': "match='rgb' / 'hue' (static; 'Using RGB' / 'Using Hue' accepted)"}, notes='Distance measures, tolerance / softness combination and the grey (Rec.709 luma) are estimates; Adobe does not publish them.')
# grade
_update('ae', 'Change to Color', route='kit', blender="Kit module gradefx (docs/reference/effects_2d/gradefx.md): HSL of pixel / From / To (Separate Color HSL, RGB nodes for the colours); matte = clamp((1 + softness - max(dh / tol_h, dl / tol_l, ds / tol_s)) / softness); Setting: channels -> lerp to To by the matte; Transforming: + (To - From) x matte; hue the short way round; Combine Color HSL.", kit="fx.change_to_color(from_color, to_color, change='hue', change_by='setting', hue_tolerance=5, lightness_tolerance=50, saturation_tolerance=50, softness=50, view_matte=0)  # gradefx", nodes=['CompositorNodeRGB', 'CompositorNodeSeparateColor', 'CompositorNodeCombineColor', 'ShaderNodeMath', 'CompositorNodePremulKey'], fidelity='~88%', params={'From': 'from_color (static)', 'To': 'to_color (static)', 'Change': "change='hue' / 'hue_lightness' / 'hue_lightness_saturation' / 'hue_saturation' (+ kit extra 'saturation'; AE labels accepted; static)", 'Change By': "change_by='setting' / 'transforming' (static)", 'Tolerance Hue / Lightness / Saturation': 'hue_tolerance (percent of the hue circle) / lightness_tolerance / saturation_tolerance', 'Softness': 'softness (percent; matte ramp to 1 + softness times the tolerances)', 'View Correction Matte': 'view_matte=1 (static)'}, notes='Matte formula and the meaning of the tolerance percentages are estimates.')
# grade
_update('ae', 'Vibrance', route='kit', blender="Kit module gradefx (docs/reference/effects_2d/gradefx.md): f = max(0, 1 + vibrance / 100 x (1 - (max - min)) x (1 - 0.7 skin)), skin = smoothstep bump at HSL hue 25 deg (half width 30 deg); c = luma + (c - luma) f. Separate Color (RGB / HSL), Math.", kit='fx.vibrance(vibrance=0)  # gradefx; also fx.lumetri(vibrance=) without the skin term', nodes=['CompositorNodeSeparateColor', 'CompositorNodeCombineColor', 'ShaderNodeMath', 'CompositorNodePremulKey'], fidelity='~88%', params={'Vibrance': 'vibrance (-100..100)'}, notes='Skin protection constants (VIBRANCE_SKIN_HUE 25, _WIDTH 30, _PROTECT 0.7) are look guesses.')
# pathops
_update('ae', 'Pucker & Bloat', route='kit', kit='shape.path_layer(name, pathops.pucker_bloat(d, amount), ...)', blender="Python on the SVG path data before shape.path_layer bakes it: every subpath as AE-style cubics (straight segments keep their handles on the vertices, arcs split at <= 90 deg), c = average of the subpath's vertices, vertex v -> v + (c - v) * amount / 100, handles h -> h - (c - h) * amount / 100 (the rule of the Lottie player's Pucker & Bloat modifier). The baked path layer has no live geometry, so this is geometry before the bake, not a node.", nodes=[], params={'Amount': 'amount -100..100 (< 0 Pucker: vertices out, handles in, spikes; > 0 Bloat: vertices in, handles out, edges bulge)'}, fidelity='~95%', notes='Each subpath (an AE path) gets its own centre; output is cubics. Animated Amount: pathops.path_frames(name, lambda f: pathops.pucker_bloat(d, a(f)), (first, last), ...).')
# pathops
_update('ae', 'Twist', route='kit', kit='shape.path_layer(name, pathops.twist_path(d, angle, center=None), ...)', blender='Python on the SVG path data before shape.path_layer bakes it: the path is flattened and split adaptively (twisted chords within 0.05 px), every point turns about the centre by angle * |p - center| / R (R = the farthest path point; > 0 clockwise). The baked path layer has no live geometry, so this is geometry before the bake, not a node.', nodes=[], params={'Angle': 'angle deg (> 0 clockwise; the farthest point turns by exactly angle)', 'Center': 'center=(x, y) px; None = bounding-box centre'}, fidelity='~85%', notes='Falloff linear in distance with R = the farthest point: our guess (AE does not publish it). Result is a polyline. Animated Angle: pathops.path_frames(name, lambda f: pathops.twist_path(d, a(f)), (first, last), ...).')
# trim_mask
_update('ae', 'Trim Paths', route='kit',
        blender="Stroke drawn between two arc-length fractions (exact coverage shader, no re-bake). Start / End / Offset are "
                "custom props driven into the path node group; the offset interval wraps past the path end back to the start "
                "(one closed subpath: measured around the loop, no seam, no extra cap; open path: two pieces, each capped).",
        kit="shape.path_layer(..., trim=(s, e), trim_offset=o); shape.key_trim(layer, start, end, frame, curve=); "
            "shape.key_trim_offset(layer, offset_turns, frame, curve=)",
        nodes=['ShaderNodeGroup', 'ShaderNodeTexImage', 'ShaderNodeMath'], fidelity='~98%',
        params={'Start / End (%)': 'start = Start / 100, end = End / 100 (key both with the AE easing)',
                'Offset (deg)': 'trim_offset = Offset / 360 (turns, any size, negative runs backwards), keyed with '
                                'shape.key_trim_offset; wraps around the path end',
                'Trim Multiple Shapes': 'Individually -> one path_layer with all subpaths (concatenated length, in the order '
                                        'of d); Simultaneously -> one path_layer per subpath with the same trim / offset keys'},
        notes="Ends take the layer linecap like AE's stroke cap. Start > End: swapped as AE does once the layer uses the offset "
              "(trim_offset or key_trim_offset); a layer without it keeps the old trim, which draws nothing then. Measured vs "
              "exact stroke geometry (tests/shape): no gap / extra cap, edge mean 0.04-1.42 code values.")
# trim_mask
_update('ae', 'Masks',
        params={'Mask Path': 'polygon points px (static) / rect / ellipse', 'Mask Feather': 'feather= px',
                'Mask Opacity': 'opacity=',
                'Mask Expansion': 'expansion= px (rect / ellipse / polygon; > 0 grows, < 0 shrinks), keyed with '
                                  'Mask.key_expansion',
                'Mode Add / Subtract / Intersect / Difference': "mode='add' / 'subtract' / 'intersect' / 'exclude'",
                'Inverted': 'invert=True', 'Mask Path animation': 'custom: see custom_hint'},
        notes="Rect / ellipse params and feather / offset / opacity / expansion are keyable (Mask.key); polygon shape is baked "
              "once (static). Expansion: rect and polygon = signed distance minus E (true offset curve, convex corners "
              "round off), ellipse = both radii + E (stays an ellipse).",
        custom_hint="Animated free-form mask: shape.path_layer per keyed shape as a matte, or bake a coverage sequence and "
                    "use sequence.sequence_alpha_layer as the matte source.")
# audio
_update('ae', 'Audio Spectrum', route='kit',
        blender="mask.bars_layer (full-height bars, baked box coverage) + node group blender2dkits.audio_spectrum.<n>.<side> "
                "between the layer alpha and 'Opacity': ShaderNodeTexCoord Object -> pixel column -> band index (FLOOR) -> a "
                "chain of ShaderNodeMix FLOAT over the inputs Band 1..n -> exact 1 px coverage of Base .. Base - level * Gain * "
                "Max H. Band levels keyed on every frame: numpy STFT (method='fft'), or one native Sound to Samples band-pass "
                "per band (method='native', the classic Blender visualiser); smoothing = F-curve modifier SMOOTH.",
        kit="audio.spectrum_layer(name, wav, rect, bands=32, color=, side='up' | 'down' | 'both', freq_range=(20, 16000), "
            "window_ms=90, db_floor=None, smooth=0); levels only: audio.spectrum(wav, fps, bands)",
        nodes=['ShaderNodeGroup', 'ShaderNodeTexCoord', 'ShaderNodeSeparateXYZ', 'ShaderNodeMath', 'ShaderNodeMix',
               'ShaderNodeTexImage', 'FModifier:SMOOTH'],
        fidelity='~85%',
        params={'Start Frequency / End Frequency': 'freq_range=(lo, hi) Hz; scale="log" | "linear" band spacing',
                'Frequency bands': 'bands',
                'Maximum Height': "max_height px (group input 'Max H', keyable); gain ('Gain', keyable)",
                'Audio Duration': 'window_ms (default 90)',
                'Audio Offset': 'frame_start (audio time 0 = start of frame_start)',
                'Thickness': 'gap (fraction of the bar pitch, default 0.25)',
                'Side Options': "side 'up' (A) / 'down' (B) / 'both' (A & B); static, built into the group",
                'Inside Color / Outside Color': 'color: one colour, or a list with one per bar',
                'Start Point / End Point': 'rect=(x, y, w, h): horizontal bars only',
                'Duration Averaging': '~ smooth=n frames (F-curve modifier SMOOTH)',
                'Display Options (Analog lines / dots), Softness, Hue Interpolation, Use Polar Path': 'not done'},
        notes="Digital bars only. Linear level: a full-scale sine = 1; db_floor=-60 maps dBFS to 0..1. Level scale not compared "
              "with AE. tests/audio: renders within 0.5 code of a numpy reference, silent frames have no bar pixel.")

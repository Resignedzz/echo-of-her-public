// VRM → GLB 转换脚本
// 使用 @pixiv/three-vrm 解析 VRM 表情，导出带命名 blend shapes 的 GLB
const fs = require('fs');
const path = require('path');
const THREE = require('three');
const { GLTFLoader } = require('three/examples/jsm/loaders/GLTFLoader.js');
const { GLTFExporter } = require('three/examples/jsm/exporters/GLTFExporter.js');
const { VRMLoaderPlugin, VRMUtils } = require('@pixiv/three-vrm');

const INPUT_VRM = path.join(__dirname, '..', 'models', 'custom-girl.vrm');
const OUTPUT_DIR = path.join(__dirname, '..', 'models');
const OUTPUT_GLB = path.join(OUTPUT_DIR, 'custom-girl.glb');

console.log('加载 VRM:', INPUT_VRM);

const loader = new GLTFLoader();
loader.register((parser) => new VRMLoaderPlugin(parser));

const vrmBuffer = fs.readFileSync(INPUT_VRM);

loader.parse(
  vrmBuffer.buffer,
  '',
  (gltf) => {
    const vrm = gltf.userData.vrm;
    
    console.log('\n========== 模型信息 ==========');
    console.log('名称:', vrm.meta?.name || '未知');
    console.log('版本:', vrm.meta?.metaVersion || '未知');
    
    // 统计 Mesh
    let meshCount = 0;
    let boneCount = 0;
    let totalVerts = 0;
    let totalTris = 0;
    let morphMeshes = [];
    
    vrm.scene.traverse((n) => {
      if (n.isMesh) {
        meshCount++;
        const verts = n.geometry.attributes.position?.count || 0;
        const tris = n.geometry.index ? n.geometry.index.count / 3 : verts / 3;
        totalVerts += verts;
        totalTris += tris;
        
        if (n.morphTargetInfluences && n.morphTargetDictionary) {
          morphMeshes.push(n);
        }
      }
      if (n.isBone) boneCount++;
    });
    
    console.log('Mesh 数量:', meshCount);
    console.log('骨骼数量:', boneCount);
    console.log('顶点数:', totalVerts.toLocaleString());
    console.log('三角面:', Math.round(totalTris).toLocaleString());
    console.log('有 Morph 的网格:', morphMeshes.length);
    
    // 输出 VRM 表情
    console.log('\n========== VRM 表情 ==========');
    
    const expressions = vrm.expressionManager?.expressions || [];
    console.log('表情数量:', expressions.length);
    
    const expressionInfo = [];
    for (const expr of expressions) {
      const name = expr.expressionName || 'unknown';
      const preset = expr.preset || 'custom';
      // 查看有多少 morph 绑定
      let morphBindCount = 0;
      if (expr.morphTargetBinds) morphBindCount = expr.morphTargetBinds.length;
      expressionInfo.push({ name, preset, morphBinds: morphBindCount });
    }
    
    console.log('\n表情列表:');
    expressionInfo.forEach(e => {
      console.log(`  ${e.name} (preset: ${e.preset}, morph绑定: ${e.morphBinds})`);
    });
    
    // 查看表情类别
    const presetGroups = {};
    expressionInfo.forEach(e => {
      if (!presetGroups[e.preset]) presetGroups[e.preset] = [];
      presetGroups[e.preset].push(e.name);
    });
    console.log('\n按 Preset 分组:');
    for (const [preset, names] of Object.entries(presetGroups)) {
      console.log(`  ${preset}: ${names.join(', ')}`);
    }
    
    // 现在需要把 VRM 的表情 morph 映射重命名为标准名称
    // 这样后面的代码可以直接用名称驱动
    
    console.log('\n========== 导出 GLB ==========');
    console.log('正在处理 morph target 命名...');
    
    // 找到头部 mesh（有 morph 的第一个 mesh 通常是脸）
    const faceMesh = morphMeshes.find(m => 
      m.name.toLowerCase().includes('face') || 
      m.name.toLowerCase().includes('head') ||
      m.name.includes('Model')
    ) || morphMeshes[0];
    
    if (!faceMesh) {
      console.error('没有找到带 morph 的网格！');
      process.exit(1);
    }
    
    console.log('使用 Mesh:', faceMesh.name, '(有', Object.keys(faceMesh.morphTargetDictionary).length, '个 morphs)');
    
    // VRM 的 morphTargetDictionary 是数字索引
    // 我们需要用 expressionManager 的信息来重命名
    // 但更好的方式是：直接用 VRM 的 expression 来驱动，不重命名 morph
    // 而是导出 VRM 的表情信息作为单独的映射表
    
    // 先尝试导出原始 GLB（保持 morph 数字索引）
    const exporter = new GLTFExporter();
    
    // 优化：移除 VRM 特定的组件，只保留几何体
    const exportScene = vrm.scene.clone();
    
    // 导出
    exporter.parse(
      exportScene,
      (result) => {
        // result is ArrayBuffer for binary
        const buffer = Buffer.from(result);
        fs.writeFileSync(OUTPUT_GLB, buffer);
        console.log('✅ GLB 已导出:', OUTPUT_GLB);
        console.log('   文件大小:', (buffer.length / 1024 / 1024).toFixed(2), 'MB');
        
        // 同时导出表情映射表
        const mapping = {
          expressions: expressionInfo.map(e => ({
            name: e.name,
            preset: e.preset,
            morphBinds: e.morphBinds
          })),
          morphMeshName: faceMesh.name,
          morphCount: Object.keys(faceMesh.morphTargetDictionary).length,
          boneCount: boneCount
        };
        
        const mappingPath = path.join(OUTPUT_DIR, 'custom-girl-expression-map.json');
        fs.writeFileSync(mappingPath, JSON.stringify(mapping, null, 2));
        console.log('✅ 表情映射表已导出:', mappingPath);
        
        // 检查是否有 ARKit 风格的 preset
        const hasBlink = expressionInfo.some(e => e.preset === 'blink' || e.name.toLowerCase().includes('blink'));
        const hasAa = expressionInfo.some(e => e.preset === 'aa' || e.name.toLowerCase().includes('aa') || e.name === 'a');
        const hasJoy = expressionInfo.some(e => e.preset === 'joy' || e.name.toLowerCase().includes('joy') || e.name.toLowerCase().includes('happy'));
        
        console.log('\n========== 表情能力检查 ==========');
        console.log('眨眼 (blink):', hasBlink ? '✅' : '❌');
        console.log('张嘴 (aa):', hasAa ? '✅' : '❌');
        console.log('开心 (joy):', hasJoy ? '✅' : '❌');
        console.log('总表情数:', expressionInfo.length);
        
        console.log('\n✅ 转换完成！');
      },
      (err) => {
        console.error('导出失败:', err);
        process.exit(1);
      },
      { binary: true, onlyVisible: false, truncateDrawRange: false }
    );
  },
  (err) => {
    console.error('解析 VRM 失败:', err);
    process.exit(1);
  }
);

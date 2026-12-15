import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';

const TEAL = 0x66d3c3;
const AMBER = 0xf0a45e;

function disposeMaterial(material) {
  if (!material) return;
  const materials = Array.isArray(material) ? material : [material];
  for (const item of materials) {
    for (const value of Object.values(item)) {
      if (value && value.isTexture) value.dispose();
    }
    item.dispose?.();
  }
}

export class ModelViewer {
  constructor(container, { mode = 'preview' } = {}) {
    this.container = container;
    this.mode = mode;
    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0x0c0f14);

    this.camera = new THREE.PerspectiveCamera(38, 1, 0.1, 50000);
    this.camera.position.set(4, 3, 6);

    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, powerPreference: 'high-performance' });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.08;
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    this.renderer.xr.enabled = mode === 'vr';
    this.renderer.setSize(container.clientWidth || 320, container.clientHeight || 240, false);
    container.appendChild(this.renderer.domElement);

    this.pivot = new THREE.Group();
    this.scene.add(this.pivot);
    this.holder = new THREE.Group();
    this.pivot.add(this.holder);

    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.07;
    this.controls.rotateSpeed = 0.75;
    this.controls.zoomSpeed = 0.85;
    this.controls.autoRotate = false;
    this.controls.autoRotateSpeed = 0.75;

    const hemi = new THREE.HemisphereLight(0xd9e8ff, 0x20180f, 1.15);
    this.scene.add(hemi);

    this.keyLight = new THREE.DirectionalLight(0xfff0df, 2.8);
    this.keyLight.position.set(4, 7, 6);
    this.keyLight.castShadow = true;
    this.keyLight.shadow.mapSize.set(1024, 1024);
    this.keyLight.shadow.bias = -0.0007;
    this.keyLight.shadow.normalBias = 0.035;
    this.scene.add(this.keyLight);

    const rim = new THREE.DirectionalLight(TEAL, 1.35);
    rim.position.set(-6, 3, -5);
    this.scene.add(rim);

    const fill = new THREE.DirectionalLight(AMBER, 0.55);
    fill.position.set(5, -2, -4);
    this.scene.add(fill);

    try {
      const pmrem = new THREE.PMREMGenerator(this.renderer);
      const environment = new RoomEnvironment();
      this.scene.environment = pmrem.fromScene(environment, 0.04).texture;
      environment.dispose?.();
      pmrem.dispose();
    } catch {
      // Environment lighting is a bonus; the scene stays lit either way.
    }

    this.floor = new THREE.Mesh(
      new THREE.PlaneGeometry(1, 1),
      new THREE.ShadowMaterial({ color: 0x000000, opacity: 0.28 })
    );
    this.floor.rotation.x = -Math.PI / 2;
    this.floor.position.y = -0.001;
    this.floor.receiveShadow = true;
    this.scene.add(this.floor);

    this.grid = null;
    this.pedestal = null;
    this._model = null;
    this._rawSize = new THREE.Vector3(1, 1, 1);
    this._maxDim = 1;
    this._baseScale = 1;
    this._userScale = 1;
    this._autoRotate = false;
    this._grabbed = null;
    this._wireframe = false;
    this._clock = new THREE.Clock();
    this._controllers = [];
    this._disposed = false;
    this._hasLoaded = false;
    this._onSessionStart = null;
    this._onSessionEnd = null;

    if (mode === 'vr') {
      this._setupVRStage();
      this._setupControllers();
    }

    this._resizeObserver = new ResizeObserver(() => this._resize());
    this._resizeObserver.observe(container);
    this._resize();

    this.renderer.setAnimationLoop(() => this._tick());
  }

  get loaded() {
    return this._hasLoaded;
  }

  async load(url) {
    this.clear();
    this._hasLoaded = false;
    const loader = new GLTFLoader();
    const gltf = await new Promise((resolve, reject) => {
      loader.load(url, resolve, undefined, (error) => {
        reject(new Error(error?.message || 'Could not load the 3D preview.'));
      });
    });

    const object = gltf.scene || gltf.scenes?.[0];
    if (!object) throw new Error('The preview file contains no scene.');

    object.traverse((child) => {
      if (!child.isMesh) return;
      child.castShadow = true;
      child.receiveShadow = true;
      const materials = Array.isArray(child.material) ? child.material : [child.material];
      for (const material of materials) {
        if (!material) continue;
        material.envMapIntensity = 0.9;
        material.needsUpdate = true;
      }
    });

    object.updateMatrixWorld(true);
    const bounds = new THREE.Box3().setFromObject(object);
    if (!bounds.isEmpty()) {
      const center = bounds.getCenter(new THREE.Vector3());
      object.position.x -= center.x;
      object.position.z -= center.z;
      object.position.y -= bounds.min.y;
    }
    object.updateMatrixWorld(true);

    const normalized = new THREE.Box3().setFromObject(object);
    const size = normalized.getSize(new THREE.Vector3());
    this._rawSize.copy(size);
    this._maxDim = Math.max(size.x, size.y, size.z, 0.001);

    this.holder.add(object);
    this._model = object;
    this._hasLoaded = true;
    this._baseScale = this.mode === 'vr' ? this._vrFitScale(size) : 1;
    this.holder.scale.setScalar(this._baseScale * this._userScale);
    this._configureStage(size);
    this.resetView();
    return size;
  }

  clear() {
    if (this._grabbed) {
      this.pivot.attach(this.holder);
      this._grabbed = null;
    }
    for (const child of [...this.holder.children]) {
      this.holder.remove(child);
      child.traverse((node) => {
        if (node.geometry) node.geometry.dispose();
        if (node.material) disposeMaterial(node.material);
      });
    }
    this._model = null;
    this._hasLoaded = false;
  }

  resetView() {
    this.pivot.rotation.set(0, 0, 0);
    this.holder.position.set(0, 0, 0);
    this.holder.quaternion.identity();
    this.holder.scale.setScalar(this._baseScale * this._userScale);
    this.controls.autoRotate = false;
    const size = this._rawSize;
    if (this.mode === 'vr') {
      this.pivot.position.y = 1.15;
      this.controls.target.set(0, 1.26, 0);
      this.camera.position.set(0.82, 1.72, 1.42);
      this.camera.near = 0.02;
      this.camera.far = 40;
    } else {
      this.pivot.position.y = 0;
      const maxDim = Math.max(size.x, size.y, size.z, 0.001);
      const distance = maxDim * 2.55;
      this.controls.target.set(0, size.y * 0.42, 0);
      this.camera.position.set(distance * 0.58, Math.max(size.y * 0.55, maxDim * 0.52), distance * 0.76);
      this.camera.near = Math.max(maxDim / 2000, 0.01);
      this.camera.far = Math.max(maxDim * 120, 50);
      this.controls.minDistance = maxDim * 0.35;
      this.controls.maxDistance = maxDim * 22;
    }
    this.camera.updateProjectionMatrix();
    this.controls.update();
    this.controls.autoRotate = this._autoRotate;
  }

  setAutoRotate(value) {
    this._autoRotate = Boolean(value);
    this.controls.autoRotate = this._autoRotate;
  }

  setWireframe(value) {
    this._wireframe = Boolean(value);
    if (!this._model) return;
    this._model.traverse((child) => {
      if (!child.isMesh) return;
      const materials = Array.isArray(child.material) ? child.material : [child.material];
      for (const material of materials) {
        if (material && 'wireframe' in material) material.wireframe = this._wireframe;
      }
    });
  }

  setUserScale(percent) {
    this._userScale = Math.max(0.1, Math.min(5, Number(percent) / 100 || 1));
    if (this.mode === 'vr') {
      this.holder.scale.setScalar(this._baseScale * this._userScale);
    }
  }

  resetTransform() {
    if (this._grabbed) {
      this.pivot.attach(this.holder);
      this._grabbed = null;
    }
    this.holder.position.set(0, 0, 0);
    this.holder.quaternion.identity();
    this.holder.scale.setScalar(this._baseScale * this._userScale);
    this.pivot.rotation.set(0, 0, 0);
  }

  frameObject() {
    this.resetView();
  }

  getRenderer() {
    return this.renderer;
  }

  _vrFitScale(size) {
    const largest = Math.max(size.x, size.y, size.z, 0.001);
    return Math.min(0.62 / largest, 0.58 / Math.max(size.y, 0.001));
  }

  _configureStage(size) {
    const maxDim = Math.max(size.x, size.y, size.z, 0.001);
    if (this.mode === 'vr') {
      this.floor.scale.setScalar(8);
      this.floor.position.y = -0.002;
      this.keyLight.position.set(1.8, 3.2, 2.1);
      this.keyLight.shadow.camera.left = -2;
      this.keyLight.shadow.camera.right = 2;
      this.keyLight.shadow.camera.top = 3;
      this.keyLight.shadow.camera.bottom = -1;
      this.keyLight.shadow.camera.near = 0.1;
      this.keyLight.shadow.camera.far = 9;
      this.keyLight.shadow.camera.updateProjectionMatrix();
      return;
    }

    if (this.grid) {
      this.scene.remove(this.grid);
      this.grid.geometry.dispose();
      this.grid.material.dispose();
    }
    const gridSize = maxDim * 4.6;
    const grid = new THREE.GridHelper(gridSize, 26, 0x394152, 0x232a35);
    grid.material.transparent = true;
    grid.material.opacity = 0.65;
    grid.position.y = 0.001;
    this.scene.add(grid);
    this.grid = grid;
    this.floor.scale.setScalar(gridSize * 1.4);
    this.floor.position.y = -0.002;

    this.keyLight.position.set(maxDim * 1.35, maxDim * 2.35, maxDim * 1.8);
    const shadowSize = maxDim * 1.7;
    this.keyLight.shadow.camera.left = -shadowSize;
    this.keyLight.shadow.camera.right = shadowSize;
    this.keyLight.shadow.camera.top = shadowSize;
    this.keyLight.shadow.camera.bottom = -shadowSize;
    this.keyLight.shadow.camera.near = maxDim * 0.05;
    this.keyLight.shadow.camera.far = maxDim * 7;
    this.keyLight.shadow.camera.updateProjectionMatrix();
  }

  _setupVRStage() {
    const pedestal = new THREE.Group();
    const column = new THREE.Mesh(
      new THREE.CylinderGeometry(0.33, 0.36, 1.1, 64, 1, false),
      new THREE.MeshStandardMaterial({ color: 0x151a22, roughness: 0.55, metalness: 0.35 })
    );
    column.position.y = 0.55;
    column.castShadow = true;
    column.receiveShadow = true;
    pedestal.add(column);

    const top = new THREE.Mesh(
      new THREE.CylinderGeometry(0.345, 0.345, 0.014, 64),
      new THREE.MeshStandardMaterial({ color: 0x202731, roughness: 0.4, metalness: 0.55 })
    );
    top.position.y = 1.105;
    top.receiveShadow = true;
    pedestal.add(top);

    const ring = new THREE.Mesh(
      new THREE.TorusGeometry(0.322, 0.0035, 8, 96),
      new THREE.MeshBasicMaterial({ color: TEAL, transparent: true, opacity: 0.75 })
    );
    ring.rotation.x = -Math.PI / 2;
    ring.position.y = 1.114;
    pedestal.add(ring);
    this.scene.add(pedestal);
    this.pedestal = pedestal;

    const floorRing = new THREE.Mesh(
      new THREE.RingGeometry(0.68, 0.685, 96),
      new THREE.MeshBasicMaterial({ color: 0x39424f, transparent: true, opacity: 0.55, side: THREE.DoubleSide })
    );
    floorRing.rotation.x = -Math.PI / 2;
    floorRing.position.y = 0.001;
    this.scene.add(floorRing);
  }

  _setupControllers() {
    this.renderer.xr.setReferenceSpaceType('local-floor');
    for (let index = 0; index < 2; index += 1) {
      const controller = this.renderer.xr.getController(index);
      const geometry = new THREE.BufferGeometry().setFromPoints([
        new THREE.Vector3(0, 0, 0),
        new THREE.Vector3(0, 0, -1),
      ]);
      const line = new THREE.Line(
        geometry,
        new THREE.LineBasicMaterial({ color: TEAL, transparent: true, opacity: 0.8 })
      );
      line.name = 'pointer';
      line.scale.z = 1.6;
      controller.add(line);
      const dot = new THREE.Mesh(
        new THREE.SphereGeometry(0.008, 12, 12),
        new THREE.MeshBasicMaterial({ color: TEAL })
      );
      controller.add(dot);

      controller.addEventListener('selectstart', () => this._grab(controller));
      controller.addEventListener('selectend', () => this._release());
      this.scene.add(controller);
      this._controllers.push(controller);

      const grip = this.renderer.xr.getControllerGrip(index);
      const gripDot = new THREE.Mesh(
        new THREE.CylinderGeometry(0.012, 0.016, 0.08, 16),
        new THREE.MeshStandardMaterial({ color: 0x252c38, roughness: 0.55, metalness: 0.4 })
      );
      gripDot.rotation.x = Math.PI / 2;
      grip.add(gripDot);
      this.scene.add(grip);
    }

    this._onSessionStart = () => {
      this.controls.enabled = false;
      this.controls.autoRotate = false;
      this.pedestal.visible = true;
    };
    this._onSessionEnd = () => {
      this._release();
      this.controls.enabled = true;
      this.controls.autoRotate = this._autoRotate;
    };
    this.renderer.xr.addEventListener('sessionstart', this._onSessionStart);
    this.renderer.xr.addEventListener('sessionend', this._onSessionEnd);
  }

  _grab(controller) {
    if (!this._hasLoaded) return;
    const raycaster = new THREE.Raycaster();
    const rotation = new THREE.Matrix4().identity().extractRotation(controller.matrixWorld);
    raycaster.ray.origin.setFromMatrixPosition(controller.matrixWorld);
    raycaster.ray.direction.set(0, 0, -1).applyMatrix4(rotation);
    const hits = raycaster.intersectObject(this.holder, true);
    if (!hits.length) return;
    controller.attach(this.holder);
    this._grabbed = controller;
  }

  _release() {
    if (this._grabbed) {
      this.pivot.attach(this.holder);
      this._grabbed = null;
    }
  }

  _pollThumbsticks() {
    const session = this.renderer.xr.getSession();
    if (!session) return;
    for (const source of session.inputSources) {
      const gamepad = source.gamepad;
      if (!gamepad || gamepad.axes.length < 4) continue;
      const x = gamepad.axes[2] || 0;
      const y = gamepad.axes[3] || 0;
      if (Math.abs(x) < 0.14 && Math.abs(y) < 0.14) continue;
      this._userScale = Math.max(0.25, Math.min(3, this._userScale * (1 - y * 0.012)));
      this.holder.scale.setScalar(this._baseScale * this._userScale);
      this.pivot.rotation.y -= x * 0.02;
    }
  }

  _tick() {
    if (this._disposed) return;
    const dt = Math.min(this._clock.getDelta(), 0.1);
    if (this.renderer.xr.isPresenting) {
      this._pollThumbsticks();
      if (this._autoRotate && !this._grabbed) this.pivot.rotation.y += dt * 0.22;
    } else {
      this.controls.update();
    }
    this.renderer.render(this.scene, this.camera);
  }

  _resize() {
    const width = Math.max(this.container.clientWidth, 1);
    const height = Math.max(this.container.clientHeight, 1);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(width, height, false);
  }

  dispose() {
    this._disposed = true;
    this.renderer.setAnimationLoop(null);
    this._resizeObserver.disconnect();
    this.clear();
    if (this.grid) {
      this.scene.remove(this.grid);
      this.grid.geometry.dispose();
      this.grid.material.dispose();
    }
    if (this._onSessionStart) this.renderer.xr.removeEventListener('sessionstart', this._onSessionStart);
    if (this._onSessionEnd) this.renderer.xr.removeEventListener('sessionend', this._onSessionEnd);
    for (const controller of this._controllers) {
      this.scene.remove(controller);
      for (const child of [...controller.children]) {
        child.geometry?.dispose();
        if (child.material) disposeMaterial(child.material);
      }
    }
    this.controls.dispose();
    this.renderer.dispose();
    this.renderer.domElement.remove();
  }
}

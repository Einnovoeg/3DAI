import SwiftUI
import SceneKit

/// SceneKit viewer that loads our exported USDZ and frames it automatically.
struct ModelViewer: NSViewRepresentable {
    var url: URL?
    var showsGrid: Bool = true

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeNSView(context: Context) -> SCNView {
        let view = SCNView()
        view.backgroundColor = NSColor(calibratedRed: 0.055, green: 0.062, blue: 0.078, alpha: 1)
        view.allowsCameraControl = true
        view.antialiasingMode = .multisampling4X
        view.autoenablesDefaultLighting = false
        view.preferredFramesPerSecond = 30
        view.rendersContinuously = false
        view.defaultCameraController.interactionMode = .orbitTurntable
        view.defaultCameraController.inertiaEnabled = true
        view.scene = emptyScene()
        return view
    }

    func updateNSView(_ view: SCNView, context: Context) {
        guard let url else {
            if context.coordinator.loaded != nil {
                view.scene = emptyScene()
                context.coordinator.loaded = nil
            }
            return
        }
        guard context.coordinator.loaded != url else { return }
        do {
            let scene = try SCNScene(url: url, options: [.checkConsistency: true])
            dress(scene)
            view.scene = scene
            view.pointOfView = scene.rootNode.childNode(withName: "viewerCamera", recursively: true)
            context.coordinator.loaded = url
        } catch {
            view.scene = emptyScene(message: "Preview unavailable")
            context.coordinator.loaded = url
        }
    }

    private func emptyScene(message: String? = nil) -> SCNScene {
        let scene = SCNScene()
        let camera = SCNNode()
        camera.name = "viewerCamera"
        camera.camera = SCNCamera()
        camera.position = SCNVector3(0, 0.4, 3)
        scene.rootNode.addChildNode(camera)
        let light = SCNNode()
        light.light = SCNLight()
        light.light?.type = .omni
        light.position = SCNVector3(2, 3, 4)
        scene.rootNode.addChildNode(light)
        return scene
    }

    private func dress(_ scene: SCNScene) {
        let bounds = scene.rootNode.boundingBox
        let minBound = bounds.min
        let maxBound = bounds.max
        guard maxBound.x >= minBound.x, maxBound.y >= minBound.y, maxBound.z >= minBound.z else { return }
        let center = SCNVector3(
            (minBound.x + maxBound.x) * 0.5,
            (minBound.y + maxBound.y) * 0.5,
            (minBound.z + maxBound.z) * 0.5
        )
        let size = max(maxBound.x - minBound.x, max(maxBound.y - minBound.y, maxBound.z - minBound.z))
        let radius = max(size, 0.02)

        // Camera
        let cameraNode = SCNNode()
        cameraNode.name = "viewerCamera"
        let camera = SCNCamera()
        camera.fieldOfView = 38
        camera.zNear = Double(radius) * 0.01
        camera.zFar = Double(radius) * 100
        cameraNode.camera = camera
        let direction = SCNVector3(0.9, 0.55, 1.25)
        cameraNode.position = SCNVector3(
            center.x + direction.x * radius * 1.9,
            center.y + direction.y * radius * 1.9,
            center.z + direction.z * radius * 1.9
        )
        let target = SCNNode()
        target.position = center
        scene.rootNode.addChildNode(target)
        let look = SCNLookAtConstraint(target: target)
        look.isGimbalLockEnabled = true
        cameraNode.constraints = [look]
        scene.rootNode.addChildNode(cameraNode)

        // Lights: soft key + fill, so the texture reads naturally.
        let key = SCNNode()
        key.light = SCNLight()
        key.light?.type = .directional
        key.light?.intensity = 900
        key.light?.castsShadow = true
        key.light?.shadowRadius = 6
        key.light?.shadowSampleCount = 8
        key.position = SCNVector3(center.x + radius * 3, center.y + radius * 4, center.z + radius * 3)
        key.look(at: center, up: SCNVector3(0, 1, 0), localFront: SCNVector3(0, -1, 0))
        scene.rootNode.addChildNode(key)

        let fill = SCNNode()
        fill.light = SCNLight()
        fill.light?.type = .ambient
        fill.light?.intensity = 420
        fill.light?.color = NSColor(calibratedWhite: 0.9, alpha: 1)
        scene.rootNode.addChildNode(fill)

        if showsGrid {
            let floor = SCNFloor()
            floor.reflectivity = 0
            floor.firstMaterial?.diffuse.contents = NSColor(calibratedRed: 0.09, green: 0.10, blue: 0.12, alpha: 0.9)
            floor.firstMaterial?.lightingModel = .constant
            let node = SCNNode(geometry: floor)
            node.position = SCNVector3(center.x, minBound.y, center.z)
            scene.rootNode.addChildNode(node)
        }

        scene.background.contents = NSColor(calibratedRed: 0.055, green: 0.062, blue: 0.078, alpha: 1)
    }

    final class Coordinator {
        var loaded: URL?
    }
}

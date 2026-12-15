module.exports = {
  version: "6.0.0",
  title: "3DAI",
  description:
    "3DAI turns a prompt, photo, video, voice note or 3D file into a printable object. It runs as an app window on this computer; export every 3D format, render spatial stereo photos and inspect the result in VR.",
  icon: "icon.png",
  menu: async (kernel, info) => {
    const installed = info.exists("app/env");
    const running = info.running("start.js");
    const url = info.local("start.js")?.url;

    if (!installed) {
      return [
        {
          icon: "fa-solid fa-download",
          text: "Install 3DAI",
          href: "install.js",
          default: true,
        },
      ];
    }

    if (running && url) {
      return [
        {
          icon: "fa-solid fa-arrow-up-right-from-square",
          text: "Open 3DAI",
          href: url,
          default: true,
        },
        {
          icon: "fa-solid fa-terminal",
          text: "Engine log",
          href: "start.js",
        },
        {
          icon: "fa-solid fa-rotate",
          text: "Update dependencies",
          href: "update.js",
        },
      ];
    }

    if (running) {
      return [
        {
          icon: "fa-solid fa-spinner",
          text: "Starting 3DAI…",
          href: "start.js",
          default: true,
        },
      ];
    }

    return [
      {
        icon: "fa-solid fa-play",
        text: "Start 3DAI",
        href: "start.js",
        default: true,
      },
      {
        icon: "fa-solid fa-rotate",
        text: "Update dependencies",
        href: "update.js",
      },
    ];
  },
};

module.exports = {
  run: [
    {
      method: "shell.run",
      params: {
        path: "app",
        venv: "{{path.resolve(cwd, 'app/env')}}",
        message: "python -m pip install -r requirements.txt",
      },
    },
    {
      method: "shell.run",
      params: {
        path: "app",
        venv: "{{path.resolve(cwd, 'app/env')}}",
        message:
          "python -m pip install -r requirements-desktop.txt || echo 'The app window needs pywebview; 3DAI will open in your browser until it is installed.'",
      },
    },
    {
      method: "notify",
      params: {
        text: "3DAI is installed. Start it to open the app window.",
      },
    },
  ],
};

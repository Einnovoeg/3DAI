module.exports = {
  run: [
    {
      method: "shell.run",
      params: {
        path: "app",
        venv: "{{path.resolve(cwd, 'app/env')}}",
        message: [
          "python -m pip install --upgrade pip",
          "python -m pip install --upgrade -r requirements.txt",
        ],
      },
    },
    {
      method: "shell.run",
      params: {
        path: "app",
        venv: "{{path.resolve(cwd, 'app/env')}}",
        message:
          "python -m pip install --upgrade -r requirements-desktop.txt || echo 'pywebview was not installed; 3DAI opens in your browser.'",
      },
    },
    {
      method: "notify",
      params: {
        text: "3DAI dependencies are up to date.",
      },
    },
  ],
};

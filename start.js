module.exports = async (kernel) => {
  const port = await kernel.port();
  const url = `http://127.0.0.1:${port}`;
  return {
    daemon: true,
    run: [
      {
        method: "shell.run",
        params: {
          venv: "{{path.resolve(cwd, 'app/env')}}",
          path: "app",
          env: {
            FORGE_HOST: "127.0.0.1",
            FORGE_PORT: String(port),
            PYTHONUNBUFFERED: "1",
          },
          message: `python desktop.py --host 127.0.0.1 --port ${port}`,
          on: [
            {
              event: "/FORGE_READY (http:\\/\\/[0-9.:]+)/",
              done: true,
            },
          ],
        },
      },
      {
        method: "local.set",
        params: {
          url,
        },
      },
    ],
  };
};

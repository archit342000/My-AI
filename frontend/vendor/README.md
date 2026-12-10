# vendor

The three Console at Rest packages at 1.7.1, packed from the design repository `console-at-rest` at commit `a78b078`:

- `archit342000-console-tokens-1.7.1.tgz`
- `archit342000-console-sphere-1.7.1.tgz`
- `archit342000-console-react-1.7.1.tgz`

They depend on each other by exact version, so they are always installed together:

```bash
npm install --save file:vendor/archit342000-console-tokens-1.7.1.tgz file:vendor/archit342000-console-sphere-1.7.1.tgz file:vendor/archit342000-console-react-1.7.1.tgz
```

To take a new version, build the design repository, run `npm pack -w @archit342000/console-tokens -w @archit342000/console-sphere -w @archit342000/console-react`, replace the three tarballs here, update the commit above, and run the command above with the new file names.

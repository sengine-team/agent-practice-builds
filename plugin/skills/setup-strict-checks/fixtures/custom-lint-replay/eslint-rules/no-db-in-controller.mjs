const REPAIR =
  "Do not import a database client from a controller. Move the query into a service module and call that service from the controller.";

function isDatabaseClient(source) {
  return source.endsWith("/db/client");
}

function isController(filename) {
  return /\/controllers\/[^/]+\.tsx?$/.test(filename);
}

function isControllerTest(filename) {
  return /\/controllers\/[^/]+\.test\.tsx?$/.test(filename);
}

function importsValue(node) {
  if (node.importKind === "type") {
    return false;
  }
  return node.specifiers.some((spec) => spec.importKind !== "type");
}

const rule = {
  meta: {
    type: "problem",
    docs: { description: REPAIR },
    messages: { dbImport: REPAIR },
    schema: [],
  },
  create(context) {
    const filename = context.filename ?? context.getFilename();
    if (!isController(filename) || isControllerTest(filename)) {
      return {};
    }
    return {
      ImportDeclaration(node) {
        if (!importsValue(node) || !isDatabaseClient(String(node.source.value))) {
          return;
        }
        context.report({ node, messageId: "dbImport" });
      },
    };
  },
};

export default rule;

const controlStatements = new Set([
  "IfStatement",
  "ForStatement",
  "ForInStatement",
  "ForOfStatement",
  "WhileStatement",
  "DoWhileStatement",
  "SwitchStatement",
  "TryStatement",
]);

function isControl(node) {
  const isElseIf = node.type === "IfStatement" && node.parent?.type === "IfStatement" && node.parent.alternate === node;

  return controlStatements.has(node.type) && !isElseIf;
}

function controlDepth(node) {
  let depth = 0;

  for (let ancestor = node; ancestor; ancestor = ancestor.parent) {
    depth += isControl(ancestor) ? 1 : 0;
  }

  return depth;
}

export default {
  meta: {
    type: "suggestion",
    docs: { description: "Limit how deeply control statements nest, counting through callbacks" },
    schema: [{ type: "object", properties: { max: { type: "integer", minimum: 0 } }, additionalProperties: false }],
    messages: { tooDeep: "Blocks are nested too deeply ({{depth}})." },
  },
  create(context) {
    const maximum = context.options[0]?.max ?? 3;

    function check(node) {
      const depth = controlDepth(node);

      if (isControl(node) && depth > maximum) {
        context.report({ loc: context.sourceCode.getFirstToken(node).loc, messageId: "tooDeep", data: { depth } });
      }
    }

    return Object.fromEntries([...controlStatements].map((type) => [type, check]));
  },
};

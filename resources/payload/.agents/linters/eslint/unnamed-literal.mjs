const smallLiterals = new Set(["0", "1", "2"]);
const constantDeclarations = new Set(["TSEnumDeclaration"]);

function isNumber(node) {
  return node.type === "Literal" && (typeof node.value === "number" || typeof node.value === "bigint");
}

function outermostSign(node) {
  let current = node;

  while (current.parent?.type === "UnaryExpression" && ["-", "+"].includes(current.parent.operator)) {
    current = current.parent;
  }

  return current;
}

function isNamingPosition(node) {
  const parent = node.parent;
  const namedBy = {
    VariableDeclarator: () => parent.init === node,
    AssignmentExpression: () => parent.right === node,
    AssignmentPattern: () => parent.right === node,
    PropertyDefinition: () => parent.value === node,
    Property: () => parent.value === node && !parent.computed,
    SwitchCase: () => parent.test === node,
    ArrowFunctionExpression: () => parent.body === node,
    ArrayExpression: () => parent.loc.start.line !== parent.loc.end.line,
    TSLiteralType: () => true,
    TSEnumMember: () => true,
  };

  return namedBy[parent?.type]?.() ?? false;
}

function enclosingStatement(node) {
  let current = node.parent;

  while (current && !/(Statement|Declaration)$/.test(current.type) && current.type !== "PropertyDefinition") {
    current = current.parent;
  }

  return current;
}

function isConstantDefinition(node) {
  const statement = enclosingStatement(node);
  const isConstant = statement?.type === "VariableDeclaration" && statement.kind === "const";
  const isOnFirstLine = statement?.loc.start.line === node.loc.start.line;

  return isOnFirstLine && (isConstant || constantDeclarations.has(statement?.type));
}

export default {
  meta: {
    type: "suggestion",
    docs: { description: "Require numbers other than 0, 1 and 2 to be named" },
    schema: [],
    messages: { unnamed: "Unnamed literal {{literal}}." },
  },
  create(context) {
    return {
      Literal(node) {
        const isUnnamed = isNumber(node) && !smallLiterals.has(node.raw);

        if (isUnnamed && !isNamingPosition(outermostSign(node)) && !isConstantDefinition(node)) {
          context.report({ node, messageId: "unnamed", data: { literal: node.raw } });
        }
      },
    };
  },
};

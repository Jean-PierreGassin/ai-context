export default {
  meta: {
    type: "suggestion",
    docs: { description: "Require braces around the body of an if" },
    schema: [],
    messages: { bracelessIf: "Expected braces after 'if'." },
  },
  create(context) {
    return {
      IfStatement(node) {
        if (node.consequent.type !== "BlockStatement") {
          context.report({ loc: context.sourceCode.getFirstToken(node).loc, messageId: "bracelessIf" });
        }
      },
    };
  },
};

const exitStatements = new Set(["ReturnStatement", "ThrowStatement", "ContinueStatement", "BreakStatement"]);

function exits(branch) {
  const statement = branch.type === "BlockStatement" ? branch.body.at(-1) : branch;

  return Boolean(statement) && exitStatements.has(statement.type);
}

export default {
  meta: {
    type: "suggestion",
    docs: { description: "Disallow an else or else if after branches that all end in return, throw, continue or break" },
    schema: [],
    messages: { elseAfterExit: "Unnecessary else after an early exit." },
  },
  create(context) {
    const sourceCode = context.sourceCode;

    return {
      IfStatement(node) {
        if (node.parent.type === "IfStatement" && node.parent.alternate === node) {
          return;
        }

        let branch = node;

        while (branch.alternate && exits(branch.consequent)) {
          const elseToken = sourceCode.getTokenBefore(branch.alternate);
          context.report({ loc: elseToken.loc, messageId: "elseAfterExit" });

          if (branch.alternate.type !== "IfStatement") {
            return;
          }

          branch = branch.alternate;
        }
      },
    };
  },
};

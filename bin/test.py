import main_lexer as lx
import main_parser as ps
import main_intropretatr as intr




test = """
#load bin/std;

create <class> Main (None) [public main] {
        string input = input:console();
        write:console(input);
}
"""

lex = lx.lex(test)

print(lex)
code = ps.Parser(lex, debug=True).parse()
print("=" * 40)
#
#
print(code)
#asdas
#
intr.Interpreter().run(code)

#ifndef LEXER_H
#define LEXER_H

#include <string>
#include <vector>
#include <unordered_map>
#include <cctype>

enum class TokenType
{
    // Keywords
    LE,
    KAR,
    WAPAS,
    DEKH,
    WARNA,
    ELIF,
    JABTAK,
    GHOOM,
    SE,
    MEIN,
    BAS,
    CHAL,
    DIKHA,
    POOCH,
    AUR,
    YA,
    HAN,
    NHI,
    KUCH_NHI,
    SANCHA,
    NEPO,

    // Memory Safety & Borrowing (Rust-style)
    UDHAAR,
    UDHAAR_BADAL,
    NAKAL,

    // Overloading (Milestone 2)
    OVERLOAD,
    OPERATOR,

    // Pointers & Rust-inspired Memory Management (Milestone 2)
    ADDRESS_OF,
    DEREF,
    MOVE,
    OWNED,
    MUT,
    CONST,
    DROP,
    SCOPE,

    // Error Handling
    PANGA,
    LAFDA,
    PAKKA,
    CHILLAO,

    // Async & Concurrency
    ASYNC,
    SABAR,

    // Module Imports
    IMPORT,
    AS,
    PACKAGE,
    EXPORT,
    NAMESPACE,
    DOUBLE_COLON,

    // Enums & Pattern Matching
    AVTAR,
    JAANCH,
    BAAKI,

    // Operators
    PLUS,
    MINUS,
    MULTIPLY,
    DIVIDE,
    MOD,
    ASSIGN,
    PLUS_ASSIGN,
    MINUS_ASSIGN,
    MUL_ASSIGN,
    DIV_ASSIGN,
    MOD_ASSIGN,
    EQUAL,
    NOT_EQUAL,
    LESS_THAN,
    GREATER_THAN,
    LESS_THAN_EQUAL,
    GREATER_THAN_EQUAL,
    NOT,
    BIT_AND,
    BIT_OR,
    BIT_XOR,
    BIT_NOT,
    SHL,
    SHR,
    BIT_AND_ASSIGN,
    BIT_OR_ASSIGN,
    BIT_XOR_ASSIGN,
    SHL_ASSIGN,
    SHR_ASSIGN,
    ARROW,
    THIN_ARROW,

    // Punctuation
    SEMICOLON,
    COMMA,
    OPEN_PAREN,
    CLOSE_PAREN,
    OPEN_BRACE,
    CLOSE_BRACE,
    DOT,
    DOT_DOT,
    ELLIPSIS,
    OPEN_SQUARE_BRACKET,
    CLOSE_SQUARE_BRACKET,
    COLON,
    QUESTION,
    // Literals
    INT_LITERAL,
    BYTE_LITERAL,
    BYTES_LITERAL,
    FLOAT_LITERAL,
    STRING_LITERAL,
    FSTRING_LITERAL,

    // Identifiers
    IDENTIFIER,

    // End of file
    END_OF_FILE,

    // Error
    ERROR
};

struct Token
{
    TokenType type;
    std::string value;
    int line;
    int column;
};

class Lexer
{
private:
    std::string source;
    size_t position;
    int line;
    int column;

    bool isAtEnd() const
    {
        return position >= source.length();
    }

    char peek() const
    {
        if (isAtEnd())
            return '\0';
        return source[position];
    };
    char advance()
    {
        if (!isAtEnd())
        {
            char currentChar = source[position++];
            if (currentChar == '\n')
            {
                line++;
                column = 1;
            }
            else
            {
                column++;
            }
            return currentChar;
        }
        return '\0';
    }

    char peekNext() const
    {
        if (position + 1 >= source.length())
            return '\0';
        return source[position + 1];
    }

public:
    Lexer(const std::string &source) : source(source), position(0), line(1), column(1) {}

    std::vector<Token> tokenize()
    {
        std::vector<Token> tokens;

        // KEYWORDS
        std::unordered_map<std::string, TokenType> keywords = {
            // Variables & Functions
            {"pakad", TokenType::LE},
            {"le", TokenType::LE},
            {"let", TokenType::LE},
            {"var", TokenType::LE},
            {"jugaad", TokenType::KAR},
            {"kar", TokenType::KAR},
            {"kaam", TokenType::KAR},
            {"def", TokenType::KAR},
            {"fn", TokenType::KAR},
            {"ye_le", TokenType::WAPAS},
            {"wapas", TokenType::WAPAS},
            {"de", TokenType::WAPAS},
            {"return", TokenType::WAPAS},

            // Conditionals
            {"dekh", TokenType::DEKH},
            {"agar", TokenType::DEKH},
            {"if", TokenType::DEKH},
            {"warna", TokenType::WARNA},
            {"nahi_toh", TokenType::WARNA},
            {"else", TokenType::WARNA},
            {"elif", TokenType::ELIF},

            // Loops & Flow Control
            {"jabtak", TokenType::JABTAK},
            {"while", TokenType::JABTAK},
            {"ghuma", TokenType::GHOOM},
            {"ghoom", TokenType::GHOOM},
            {"har", TokenType::GHOOM},
            {"for", TokenType::GHOOM},
            {"se", TokenType::SE},
            {"from", TokenType::SE},
            {"mein", TokenType::MEIN},
            {"andar", TokenType::MEIN},
            {"in", TokenType::MEIN},
            {"bas_kar", TokenType::BAS},
            {"bas", TokenType::BAS},
            {"break", TokenType::BAS},
            {"aage_badh", TokenType::CHAL},
            {"chal", TokenType::CHAL},
            {"continue", TokenType::CHAL},

            // OOP
            {"biradari", TokenType::SANCHA},
            {"vibe", TokenType::SANCHA},
            {"class", TokenType::SANCHA},
            {"sancha", TokenType::SANCHA},
            {"roop", TokenType::SANCHA},
            {"nepo", TokenType::NEPO},
            {"extends", TokenType::NEPO},
            {"inherits", TokenType::NEPO},

            // Input / Output
            {"dikha", TokenType::DIKHA},
            {"flex", TokenType::DIKHA},
            {"bol", TokenType::DIKHA},
            {"print", TokenType::DIKHA},
            {"bata", TokenType::POOCH},
            {"pooch", TokenType::POOCH},
            {"puch", TokenType::POOCH},
            {"input", TokenType::POOCH},

            // Logic
            {"aur", TokenType::AUR},
            {"and", TokenType::AUR},
            {"ya", TokenType::YA},
            {"or", TokenType::YA},
            {"not", TokenType::NOT},

            // Literals
            {"han", TokenType::HAN},
            {"haan", TokenType::HAN},
            {"sach", TokenType::HAN},
            {"real", TokenType::HAN},
            {"true", TokenType::HAN},
            {"nhi", TokenType::NHI},
            {"nahi", TokenType::NHI},
            {"na", TokenType::NHI},
            {"jhooth", TokenType::NHI},
            {"cap", TokenType::NHI},
            {"false", TokenType::NHI},
            {"nalla", TokenType::KUCH_NHI},
            {"khali", TokenType::KUCH_NHI},
            {"kuch_nhi", TokenType::KUCH_NHI},
            {"kuch_nahi", TokenType::KUCH_NHI},
            {"null", TokenType::KUCH_NHI},
            {"none", TokenType::KUCH_NHI},
            {"nil", TokenType::KUCH_NHI},

            // Memory Safety & Borrowing
            {"udhaar", TokenType::UDHAAR},
            {"borrow", TokenType::UDHAAR},
            {"ref", TokenType::UDHAAR},
            {"udhaar_badal", TokenType::UDHAAR_BADAL},
            {"udhaar_badlo", TokenType::UDHAAR_BADAL},
            {"borrow_mut", TokenType::UDHAAR_BADAL},
            {"nakal", TokenType::NAKAL},
            {"clone", TokenType::NAKAL},
            {"copy", TokenType::NAKAL},

            // Error Handling
            {"panga", TokenType::PANGA},
            {"koshish", TokenType::PANGA},
            {"try", TokenType::PANGA},
            {"lafda", TokenType::LAFDA},
            {"sambhal", TokenType::LAFDA},
            {"catch", TokenType::LAFDA},
            {"except", TokenType::LAFDA},
            {"pakka", TokenType::PAKKA},
            {"hamesha", TokenType::PAKKA},
            {"finally", TokenType::PAKKA},
            {"chillao", TokenType::CHILLAO},
            {"fek", TokenType::CHILLAO},
            {"throw", TokenType::CHILLAO},
            {"raise", TokenType::CHILLAO},

            // Async & Concurrency
            {"async", TokenType::ASYNC},
            {"side_mein", TokenType::ASYNC},
            {"asar", TokenType::ASYNC},
            {"sabar", TokenType::SABAR},
            {"await", TokenType::SABAR},

            // Module Imports
            {"bula", TokenType::IMPORT},
            {"chura", TokenType::IMPORT},
            {"lao", TokenType::IMPORT},
            {"shamil", TokenType::IMPORT},
            {"import", TokenType::IMPORT},
            {"jaise", TokenType::AS},
            {"as", TokenType::AS},

            // Module Packaging & Exports
            {"potli", TokenType::PACKAGE},
            {"dibbi", TokenType::PACKAGE},
            {"bundle", TokenType::PACKAGE},
            {"package", TokenType::PACKAGE},
            {"pkg", TokenType::PACKAGE},
            {"bech", TokenType::EXPORT},
            {"khula", TokenType::EXPORT},
            {"baahar", TokenType::EXPORT},
            {"export", TokenType::EXPORT},
            {"pub", TokenType::EXPORT},

            // Namespaces
            {"mohalla", TokenType::NAMESPACE},
            {"pados", TokenType::NAMESPACE},
            {"namespace", TokenType::NAMESPACE},
            {"ns", TokenType::NAMESPACE},

            // Enums & Pattern Matching
            {"avtar", TokenType::AVTAR},
            {"kism", TokenType::AVTAR},
            {"enum", TokenType::AVTAR},
            {"jaanch", TokenType::JAANCH},
            {"parakh", TokenType::JAANCH},
            {"match", TokenType::JAANCH},
            {"baaki", TokenType::BAAKI},
            {"default", TokenType::BAAKI},

            // Function Overloading
            {"bahuroop", TokenType::OVERLOAD},
            {"aur_ek", TokenType::OVERLOAD},
            {"ek_aur", TokenType::OVERLOAD},
            {"overload", TokenType::OVERLOAD},
            {"multimethod", TokenType::OVERLOAD},

            // Operator Overloading
            {"tantrik", TokenType::OPERATOR},
            {"kriya", TokenType::OPERATOR},
            {"operator", TokenType::OPERATOR},
            {"op", TokenType::OPERATOR},

            // Address-Of
            {"patta", TokenType::ADDRESS_OF},
            {"thikana", TokenType::ADDRESS_OF},
            {"addr", TokenType::ADDRESS_OF},
            {"address_of", TokenType::ADDRESS_OF},
            {"ptr", TokenType::ADDRESS_OF},

            // Dereference
            {"asli", TokenType::DEREF},
            {"deref", TokenType::DEREF},
            {"val", TokenType::DEREF},
            {"dereference", TokenType::DEREF},
            {"dekh_patta", TokenType::DEREF},
            {"uthha", TokenType::DEREF},

            // Move Semantics
            {"rawana", TokenType::MOVE},
            {"khisko", TokenType::MOVE},
            {"chal_nikal", TokenType::MOVE},
            {"move", TokenType::MOVE},

            // Ownership
            {"malik", TokenType::OWNED},
            {"kabza", TokenType::OWNED},
            {"malkiyat", TokenType::OWNED},
            {"own", TokenType::OWNED},
            {"owned", TokenType::OWNED},
            {"owner", TokenType::OWNED},

            // Mutability
            {"badal", TokenType::MUT},
            {"badlo", TokenType::MUT},
            {"mut", TokenType::MUT},
            {"mutable", TokenType::MUT},

            // Immutability / Const
            {"atal", TokenType::CONST},
            {"sthir", TokenType::CONST},
            {"const", TokenType::CONST},
            {"immut", TokenType::CONST},

            // Drop
            {"khatam", TokenType::DROP},
            {"alvida", TokenType::DROP},
            {"visarjan", TokenType::DROP},
            {"drop", TokenType::DROP},
            {"dispose", TokenType::DROP},

            // Scope
            {"daayra", TokenType::SCOPE},
            {"seema", TokenType::SCOPE},
            {"elaqa", TokenType::SCOPE},
            {"scope", TokenType::SCOPE},
            {"lifetime", TokenType::SCOPE}};

        while (!isAtEnd())
        {
            char currentChar = peek();

            // --------------------------------
            // Whitespace handling
            // --------------------------------
            if (currentChar == ' ' ||
                currentChar == '\t' ||
                currentChar == '\r' ||
                currentChar == '\n')
            {
                advance();
                continue;
            }

            int tokenLine = line;
            int tokenColumn = column;

            // --------------------------------
            // Comment handling
            // --------------------------------

            // Single-line comment //
            if (currentChar == '/' && peekNext() == '/')
            {
                while (!isAtEnd() && peek() != '\n')
                {
                    advance();
                }

                continue;
            }

            // Multi-line comment /*
            else if (currentChar == '/' && peekNext() == '*')
            {
                advance(); // consume '/'
                advance(); // consume '*'

                bool terminated = false;

                while (!isAtEnd())
                {
                    if (peek() == '*' && peekNext() == '/')
                    {
                        advance(); // consume '*'
                        advance(); // consume '/'
                        terminated = true;
                        break;
                    }

                    advance();
                }

                // Unterminated block comment
                if (!terminated)
                {
                    tokens.push_back({TokenType::ERROR,
                                      "💤 Comment likhte-likhte so gaye kya? '*/' lagana bhool gaye!",
                                      tokenLine,
                                      tokenColumn});
                }

                continue;
            }


            // --------------------------------
            // F-String literals (f"..." or f'...' or F"..." or F'...')
            // --------------------------------
            if ((currentChar == 'f' || currentChar == 'F') &&
                (peekNext() == '"' || peekNext() == '\''))
            {
                advance(); // consume 'f' or 'F'
                char quote = advance(); // consume opening quote

                std::string value;
                bool terminated = false;

                while (!isAtEnd())
                {
                    char c = peek();

                    if (c == quote)
                    {
                        advance();
                        terminated = true;
                        break;
                    }

                    if (c == '\\')
                    {
                        advance();

                        if (isAtEnd())
                            break;

                        char escaped = advance();

                        switch (escaped)
                        {
                        case 'n':
                            value += '\n';
                            break;
                        case 't':
                            value += '\t';
                            break;
                        case '"':
                            value += '"';
                            break;
                        case '\'':
                            value += '\'';
                            break;
                        case '\\':
                            value += '\\';
                            break;
                        default:
                            value += escaped;
                            break;
                        }
                    }
                    else
                    {
                        value += advance();
                    }
                }

                if (!terminated)
                {
                    tokens.push_back({TokenType::ERROR, "😒 F-string khol ke chhod diya... band tera baap karega?", tokenLine, tokenColumn});
                }
                else
                {
                    tokens.push_back({TokenType::FSTRING_LITERAL, value, tokenLine, tokenColumn});
                }

                continue;
            }

            // --------------------------------
            // Bytes literals (b"..." or b'...' or B"..." or B'...')
            // --------------------------------
            if ((currentChar == 'b' || currentChar == 'B') &&
                (peekNext() == '"' || peekNext() == '\''))
            {
                advance(); // consume 'b' or 'B'
                char quote = advance(); // consume opening quote

                std::string value;
                bool terminated = false;

                while (!isAtEnd())
                {
                    char c = peek();

                    if (c == quote)
                    {
                        advance();
                        terminated = true;
                        break;
                    }

                    if (c == '\\')
                    {
                        advance();

                        if (isAtEnd())
                            break;

                        char escaped = advance();

                        switch (escaped)
                        {
                        case 'n':
                            value += '\n';
                            break;
                        case 't':
                            value += '\t';
                            break;
                        case 'r':
                            value += '\r';
                            break;
                        case '0':
                            value += '\0';
                            break;
                        case '"':
                            value += '"';
                            break;
                        case '\'':
                            value += '\'';
                            break;
                        case '\\':
                            value += '\\';
                            break;
                        case 'e':
                        case 'E':
                            value += '\x1b';
                            break;
                        case 'x':
                        case 'X':
                        {
                            if (!isAtEnd() && std::isxdigit(static_cast<unsigned char>(peek())))
                            {
                                char h1 = advance();
                                std::string hexStr = {h1};
                                if (!isAtEnd() && std::isxdigit(static_cast<unsigned char>(peek())))
                                {
                                    hexStr += advance();
                                }
                                char byteVal = static_cast<char>(std::stoi(hexStr, nullptr, 16));
                                value += byteVal;
                            }
                            else
                            {
                                value += escaped;
                            }
                            break;
                        }
                        default:
                            value += escaped;
                            break;
                        }
                    }
                    else
                    {
                        value += advance();
                    }
                }

                if (!terminated)
                {
                    tokens.push_back({TokenType::ERROR, "Bytes literal khol ke chhod diya... band tera baap karega?", tokenLine, tokenColumn});
                }
                else
                {
                    tokens.push_back({TokenType::BYTES_LITERAL, value, tokenLine, tokenColumn});
                }

                continue;
            }

            // --------------------------------
            // Identifiers / Keywords
            // --------------------------------
            if (std::isalpha(currentChar) || currentChar == '_')
            {
                std::string value;

                while (!isAtEnd() &&
                       (std::isalnum(peek()) || peek() == '_'))
                {
                    value += advance();
                }

                auto it = keywords.find(value);

                if (it != keywords.end())
                {
                    tokens.push_back({it->second,
                                      value,
                                      tokenLine,
                                      tokenColumn});
                }
                else
                {
                    tokens.push_back({TokenType::IDENTIFIER,
                                      value,
                                      tokenLine,
                                      tokenColumn});
                }

                continue;
            }

            // --------------------------------
            // Number literals
            // --------------------------------
            // Hex numbers: 0x... / 0X...
            if (currentChar == '0' && (peekNext() == 'x' || peekNext() == 'X'))
            {
                std::string value;
                value += advance(); // '0'
                value += advance(); // 'x' or 'X'
                while (!isAtEnd() && std::isxdigit(peek()))
                {
                    value += advance();
                }
                if (!isAtEnd() && (peek() == 'b' || peek() == 'B') &&
                    (position + 1 >= source.size() || (!std::isalnum(peekNext()) && peekNext() != '_')))
                {
                    advance(); // consume 'b'
                    tokens.push_back({TokenType::BYTE_LITERAL, value, tokenLine, tokenColumn});
                }
                else
                {
                    tokens.push_back({TokenType::INT_LITERAL, value, tokenLine, tokenColumn});
                }
                continue;
            }

            // Binary numbers: 0b0101...
            if (currentChar == '0' && (peekNext() == 'b' || peekNext() == 'B') &&
                (position + 2 < source.size() && (source[position + 2] == '0' || source[position + 2] == '1')))
            {
                std::string value;
                value += advance(); // '0'
                value += advance(); // 'b' or 'B'
                while (!isAtEnd() && (peek() == '0' || peek() == '1'))
                {
                    value += advance();
                }
                if (!isAtEnd() && (peek() == 'b' || peek() == 'B') &&
                    (position + 1 >= source.size() || (!std::isalnum(peekNext()) && peekNext() != '_')))
                {
                    advance(); // consume 'b'
                    tokens.push_back({TokenType::BYTE_LITERAL, value, tokenLine, tokenColumn});
                }
                else
                {
                    tokens.push_back({TokenType::INT_LITERAL, value, tokenLine, tokenColumn});
                }
                continue;
            }

            if (std::isdigit(currentChar))
            {
                std::string value;
                bool isFloat = false;

                while (!isAtEnd() && std::isdigit(peek()))
                {
                    value += advance();
                }

                // Check for decimal point
                if (peek() == '.' && std::isdigit(peekNext()))
                {
                    isFloat = true;

                    value += advance(); // consume '.'

                    while (!isAtEnd() && std::isdigit(peek()))
                    {
                        value += advance();
                    }
                }

                // Suffixes: 'b' for byte, 'f' for float
                if (!isFloat && (peek() == 'b' || peek() == 'B') &&
                    (position + 1 >= source.size() || (!std::isalnum(peekNext()) && peekNext() != '_')))
                {
                    advance(); // consume 'b'
                    tokens.push_back({TokenType::BYTE_LITERAL, value, tokenLine, tokenColumn});
                    continue;
                }
                if ((peek() == 'f' || peek() == 'F') &&
                    (position + 1 >= source.size() || (!std::isalnum(peekNext()) && peekNext() != '_')))
                {
                    value += advance(); // consume 'f' and retain suffix in token value
                    tokens.push_back({TokenType::FLOAT_LITERAL, value, tokenLine, tokenColumn});
                    continue;
                }

                tokens.push_back({isFloat ? TokenType::FLOAT_LITERAL
                                          : TokenType::INT_LITERAL,
                                  value,
                                  tokenLine,
                                  tokenColumn});

                continue;
            }


            // --------------------------------
            // String literals
            // Supports both "..." and '...'
            // --------------------------------
            if (currentChar == '"' || currentChar == '\'')
            {
                char quote = currentChar;

                advance(); // consume opening quote

                std::string value;
                bool terminated = false;

                while (!isAtEnd())
                {
                    char c = peek();

                    // Closing quote
                    if (c == quote)
                    {
                        advance();
                        terminated = true;
                        break;
                    }

                    // Escape characters
                    if (c == '\\')
                    {
                        advance();

                        if (isAtEnd())
                            break;

                        char escaped = advance();

                        switch (escaped)
                        {
                        case 'n':
                            value += '\n';
                            break;

                        case 't':
                            value += '\t';
                            break;

                        case 'r':
                            value += '\r';
                            break;

                        case '0':
                            value += '\0';
                            break;

                        case 'e':
                        case 'E':
                            value += '\x1b';
                            break;

                        case 'x':
                        case 'X':
                        {
                            if (!isAtEnd() && std::isxdigit(static_cast<unsigned char>(peek())))
                            {
                                char h1 = advance();
                                std::string hexStr = {h1};
                                if (!isAtEnd() && std::isxdigit(static_cast<unsigned char>(peek())))
                                {
                                    hexStr += advance();
                                }
                                char byteVal = static_cast<char>(std::stoi(hexStr, nullptr, 16));
                                value += byteVal;
                            }
                            else
                            {
                                value += escaped;
                            }
                            break;
                        }

                        case '"':
                            value += '"';
                            break;

                        case '\'':
                            value += '\'';
                            break;

                        case '\\':
                            value += '\\';
                            break;

                        default:
                            value += escaped;
                            break;
                        }
                    }
                    else
                    {
                        value += advance();
                    }
                }

                // Unterminated string
                if (!terminated)
                {
                    tokens.push_back({TokenType::ERROR, "😒 String khol ke chhod diya... band tera baap karega?", tokenLine, tokenColumn});
                }
                else
                {
                    tokens.push_back({TokenType::STRING_LITERAL, value, tokenLine, tokenColumn});
                }

                continue;
            }

            // --------------------------------
            // Triple & Double Character Operators
            // --------------------------------

            if (currentChar == '<' && peekNext() == '<' && position + 2 < source.length() && source[position + 2] == '=')
            {
                advance();
                advance();
                advance();

                tokens.push_back({TokenType::SHL_ASSIGN, "<<=", tokenLine, tokenColumn});

                continue;
            }

            else if (currentChar == '>' && peekNext() == '>' && position + 2 < source.length() && source[position + 2] == '=')
            {
                advance();
                advance();
                advance();

                tokens.push_back({TokenType::SHR_ASSIGN, ">>=", tokenLine, tokenColumn});

                continue;
            }

            else if (currentChar == '<' && peekNext() == '<')
            {
                advance();
                advance();

                tokens.push_back({TokenType::SHL, "<<", tokenLine, tokenColumn});

                continue;
            }

            else if (currentChar == '>' && peekNext() == '>')
            {
                advance();
                advance();

                tokens.push_back({TokenType::SHR, ">>", tokenLine, tokenColumn});

                continue;
            }

            else if (currentChar == '+' && peekNext() == '=')
            {
                advance();
                advance();

                tokens.push_back({TokenType::PLUS_ASSIGN, "+=", tokenLine, tokenColumn});

                continue;
            }

            else if (currentChar == '-' && peekNext() == '=')
            {
                advance();
                advance();

                tokens.push_back({TokenType::MINUS_ASSIGN, "-=", tokenLine, tokenColumn});

                continue;
            }

            else if (currentChar == '*' && peekNext() == '=')
            {
                advance();
                advance();

                tokens.push_back({TokenType::MUL_ASSIGN, "*=", tokenLine, tokenColumn});

                continue;
            }

            else if (currentChar == '/' && peekNext() == '=')
            {
                advance();
                advance();

                tokens.push_back({TokenType::DIV_ASSIGN, "/=", tokenLine, tokenColumn});

                continue;
            }

            else if (currentChar == '%' && peekNext() == '=')
            {
                advance();
                advance();

                tokens.push_back({TokenType::MOD_ASSIGN, "%=", tokenLine, tokenColumn});

                continue;
            }

            else if (currentChar == '^' && peekNext() == '=')
            {
                advance();
                advance();

                tokens.push_back({TokenType::BIT_XOR_ASSIGN, "^=", tokenLine, tokenColumn});

                continue;
            }

            else if (currentChar == '=' && peekNext() == '=')
            {
                advance();
                advance();

                tokens.push_back({TokenType::EQUAL, "==", tokenLine, tokenColumn});

                continue;
            }

            else if (currentChar == '=' && peekNext() == '>')
            {
                advance();
                advance();

                tokens.push_back({TokenType::ARROW, "=>", tokenLine, tokenColumn});

                continue;
            }

            else if (currentChar == '-' && peekNext() == '>')
            {
                advance();
                advance();

                tokens.push_back({TokenType::THIN_ARROW, "->", tokenLine, tokenColumn});

                continue;
            }

            else if (currentChar == '!' && peekNext() == '=')
            {
                advance();
                advance();

                tokens.push_back({TokenType::NOT_EQUAL, "!=", tokenLine, tokenColumn});

                continue;
            }

            else if (currentChar == '<' && peekNext() == '=')
            {
                advance();
                advance();

                tokens.push_back({TokenType::LESS_THAN_EQUAL, "<=", tokenLine, tokenColumn});

                continue;
            }

            else if (currentChar == '>' && peekNext() == '=')
            {
                advance();
                advance();

                tokens.push_back({TokenType::GREATER_THAN_EQUAL, ">=", tokenLine, tokenColumn});

                continue;
            }

            // --------------------------------
            // Single Character Operators
            // --------------------------------

            switch (currentChar)
            {
            case '+':
                advance();
                tokens.push_back({TokenType::PLUS, "+", tokenLine, tokenColumn});
                break;

            case '-':
                advance();
                tokens.push_back({TokenType::MINUS, "-", tokenLine, tokenColumn});
                break;

            case '*':
                advance();
                tokens.push_back({TokenType::MULTIPLY, "*", tokenLine, tokenColumn});
                break;

            case '/':
                advance();
                tokens.push_back({TokenType::DIVIDE, "/", tokenLine, tokenColumn});
                break;

            case '%':
                advance();
                tokens.push_back({TokenType::MOD, "%", tokenLine, tokenColumn});
                break;

            case '=':
                advance();
                tokens.push_back({TokenType::ASSIGN, "=", tokenLine, tokenColumn});
                break;

            case '<':
                advance();
                tokens.push_back({TokenType::LESS_THAN, "<", tokenLine, tokenColumn});
                break;

            case '>':
                advance();
                tokens.push_back({TokenType::GREATER_THAN, ">", tokenLine, tokenColumn});
                break;

            case '!':
                advance();
                tokens.push_back({TokenType::NOT, "!", tokenLine, tokenColumn});
                break;

                // --------------------------------
                // Punctuation
                // --------------------------------

            case ';':
                advance();
                  tokens.push_back({TokenType::SEMICOLON, ";",tokenLine,tokenColumn});
                break;

            case ',':
                advance();
                tokens.push_back({TokenType::COMMA, ",", tokenLine, tokenColumn});
                break;

            case '(':
                advance();
                tokens.push_back({TokenType::OPEN_PAREN, "(", tokenLine, tokenColumn});
                break;

            case ')':
                advance();
                tokens.push_back({TokenType::CLOSE_PAREN, ")", tokenLine, tokenColumn});
                break;

            case '{':
                advance();
                tokens.push_back({TokenType::OPEN_BRACE, "{", tokenLine, tokenColumn});
                break;

            case '}':
                advance();
                tokens.push_back({TokenType::CLOSE_BRACE, "}", tokenLine, tokenColumn});
                break;

            case '[':
                advance();
                tokens.push_back({TokenType::OPEN_SQUARE_BRACKET, "[", tokenLine, tokenColumn});
                break;

            case ']':
                advance();
                  tokens.push_back({TokenType::CLOSE_SQUARE_BRACKET, "]",tokenLine,tokenColumn});
                break;

            case '.':
                if (peekNext() == '.' && position + 2 < source.length() && source[position + 2] == '.')
                {
                    advance(); // 1st dot
                    advance(); // 2nd dot
                    advance(); // 3rd dot
                    tokens.push_back({TokenType::ELLIPSIS, "...", tokenLine, tokenColumn});
                }
                else if (peekNext() == '.')
                {
                    advance(); // 1st dot
                    advance(); // 2nd dot
                    tokens.push_back({TokenType::DOT_DOT, "..", tokenLine, tokenColumn});
                }
                else
                {
                    advance();
                    tokens.push_back({TokenType::DOT, ".", tokenLine, tokenColumn});
                }
                break;

            case '&':
                if (peekNext() == '&')
                {
                    advance(); // 1st &
                    advance(); // 2nd &
                    tokens.push_back({TokenType::AUR, "&&", tokenLine, tokenColumn});
                }
                else if (peekNext() == '=')
                {
                    advance(); // &
                    advance(); // =
                    tokens.push_back({TokenType::BIT_AND_ASSIGN, "&=", tokenLine, tokenColumn});
                }
                else
                {
                    advance();
                    tokens.push_back({TokenType::ADDRESS_OF, "&", tokenLine, tokenColumn});
                }
                break;

            case '|':
                if (peekNext() == '|')
                {
                    advance(); // 1st |
                    advance(); // 2nd |
                    tokens.push_back({TokenType::YA, "||", tokenLine, tokenColumn});
                }
                else if (peekNext() == '=')
                {
                    advance(); // |
                    advance(); // =
                    tokens.push_back({TokenType::BIT_OR_ASSIGN, "|=", tokenLine, tokenColumn});
                }
                else
                {
                    advance();
                    tokens.push_back({TokenType::BIT_OR, "|", tokenLine, tokenColumn});
                }
                break;

            case '^':
                advance();
                tokens.push_back({TokenType::BIT_XOR, "^", tokenLine, tokenColumn});
                break;

            case '~':
                advance();
                tokens.push_back({TokenType::BIT_NOT, "~", tokenLine, tokenColumn});
                break;

            case ':':
                if (peekNext() == ':')
                {
                    advance(); // 1st :
                    advance(); // 2nd :
                    tokens.push_back({TokenType::DOUBLE_COLON, "::", tokenLine, tokenColumn});
                }
                else
                {
                    advance();
                    tokens.push_back({TokenType::COLON, ":", tokenLine, tokenColumn});
                }
                break;

            case '?':
                advance();
                tokens.push_back({TokenType::QUESTION, "?", tokenLine, tokenColumn});
                break;

                // --------------------------------
                // Unknown character
                // --------------------------------

            default:
                if (static_cast<unsigned char>(currentChar) >= 0x80)
                {
                    std::string utfVal = "";
                    while (!isAtEnd() && static_cast<unsigned char>(peek()) >= 0x80)
                    {
                        utfVal += advance();
                    }
                    while (!isAtEnd() && (std::isalnum(static_cast<unsigned char>(peek())) || peek() == '_' || static_cast<unsigned char>(peek()) >= 0x80))
                    {
                        utfVal += advance();
                    }
                    tokens.push_back({TokenType::IDENTIFIER, utfVal, tokenLine, tokenColumn});
                    break;
                }
                advance();

                tokens.push_back({TokenType::ERROR, std::string("😭 Chi sasura! Ye kaisa alien symbol ghusa diye ho code mein: ") + currentChar, tokenLine, tokenColumn});

                break;
            }
        }

        // --------------------------------
        // EOF token
        // --------------------------------

          tokens.push_back({TokenType::END_OF_FILE, "", line, column});

        return tokens;
    }

    static std::string tokenTypeToString(TokenType type)
    {
        switch (type)
        {
        // Keywords
        case TokenType::LE:
            return "LE";
        case TokenType::KAR:
            return "KAR";
        case TokenType::WAPAS:
            return "WAPAS";
        case TokenType::DEKH:
            return "DEKH";
        case TokenType::WARNA:
            return "WARNA";
        case TokenType::ELIF:
            return "ELIF";
        case TokenType::JABTAK:
            return "JABTAK";
        case TokenType::GHOOM:
            return "GHOOM";
        case TokenType::SE:
            return "SE";
        case TokenType::MEIN:
            return "MEIN";
        case TokenType::BAS:
            return "BAS";
        case TokenType::CHAL:
            return "CHAL";
        case TokenType::DIKHA:
            return "DIKHA";
        case TokenType::POOCH:
            return "POOCH";
        case TokenType::AUR:
            return "AUR";
        case TokenType::YA:
            return "YA";
        case TokenType::HAN:
            return "HAN";
        case TokenType::NHI:
            return "NHI";
        case TokenType::KUCH_NHI:
            return "KUCH_NHI";
        case TokenType::SANCHA:
            return "SANCHA";
        case TokenType::NEPO:
            return "NEPO";
        case TokenType::ASYNC:
            return "ASYNC";
        case TokenType::SABAR:
            return "SABAR";

        // Literals / identifiers
        case TokenType::IDENTIFIER:
            return "IDENTIFIER";
        case TokenType::INT_LITERAL:
            return "INT_LITERAL";
        case TokenType::BYTE_LITERAL:
            return "BYTE_LITERAL";
        case TokenType::BYTES_LITERAL:
            return "BYTES_LITERAL";
        case TokenType::FLOAT_LITERAL:
            return "FLOAT_LITERAL";
        case TokenType::STRING_LITERAL:
            return "STRING_LITERAL";
        case TokenType::FSTRING_LITERAL:
            return "FSTRING_LITERAL";

        // Operators
        case TokenType::PLUS:
            return "PLUS";
        case TokenType::MINUS:
            return "MINUS";
        case TokenType::MULTIPLY:
            return "MULTIPLY";
        case TokenType::DIVIDE:
            return "DIVIDE";
        case TokenType::MOD:
            return "MOD";

        case TokenType::ASSIGN:
            return "ASSIGN";
        case TokenType::PLUS_ASSIGN:
            return "PLUS_ASSIGN";
        case TokenType::MINUS_ASSIGN:
            return "MINUS_ASSIGN";
        case TokenType::MUL_ASSIGN:
            return "MUL_ASSIGN";
        case TokenType::DIV_ASSIGN:
            return "DIV_ASSIGN";
        case TokenType::MOD_ASSIGN:
            return "MOD_ASSIGN";
        case TokenType::EQUAL:
            return "EQUAL";
        case TokenType::NOT_EQUAL:
            return "NOT_EQUAL";
        case TokenType::LESS_THAN:
            return "LESS_THAN";
        case TokenType::LESS_THAN_EQUAL:
            return "LESS_THAN_EQUAL";
        case TokenType::GREATER_THAN:
            return "GREATER_THAN";
        case TokenType::GREATER_THAN_EQUAL:
            return "GREATER_THAN_EQUAL";
        case TokenType::NOT:
            return "NOT";
        case TokenType::BIT_AND:
            return "BIT_AND";
        case TokenType::BIT_OR:
            return "BIT_OR";
        case TokenType::BIT_XOR:
            return "BIT_XOR";
        case TokenType::BIT_NOT:
            return "BIT_NOT";
        case TokenType::SHL:
            return "SHL";
        case TokenType::SHR:
            return "SHR";
        case TokenType::BIT_AND_ASSIGN:
            return "BIT_AND_ASSIGN";
        case TokenType::BIT_OR_ASSIGN:
            return "BIT_OR_ASSIGN";
        case TokenType::BIT_XOR_ASSIGN:
            return "BIT_XOR_ASSIGN";
        case TokenType::SHL_ASSIGN:
            return "SHL_ASSIGN";
        case TokenType::SHR_ASSIGN:
            return "SHR_ASSIGN";
        case TokenType::ARROW:
            return "ARROW";
        case TokenType::THIN_ARROW:
            return "THIN_ARROW";

        // Punctuation
        case TokenType::SEMICOLON:
            return "SEMICOLON";
        case TokenType::COMMA:
            return "COMMA";
        case TokenType::DOT:
            return "DOT";
        case TokenType::DOT_DOT:
            return "DOT_DOT";
        case TokenType::ELLIPSIS:
            return "ELLIPSIS";

        case TokenType::OPEN_PAREN:
            return "OPEN_PAREN";
        case TokenType::CLOSE_PAREN:
            return "CLOSE_PAREN";

        case TokenType::OPEN_BRACE:
            return "OPEN_BRACE";
        case TokenType::CLOSE_BRACE:
            return "CLOSE_BRACE";

        case TokenType::OPEN_SQUARE_BRACKET:
            return "OPEN_SQUARE_BRACKET";
        case TokenType::CLOSE_SQUARE_BRACKET:
            return "CLOSE_SQUARE_BRACKET";
        case TokenType::COLON:
            return "COLON";
        case TokenType::DOUBLE_COLON:
            return "DOUBLE_COLON";
        case TokenType::PACKAGE:
            return "PACKAGE";
        case TokenType::EXPORT:
            return "EXPORT";
        case TokenType::NAMESPACE:
            return "NAMESPACE";
        case TokenType::QUESTION:
            return "QUESTION";

        // Special
        case TokenType::ERROR:
            return "ERROR";
        case TokenType::END_OF_FILE:
            return "END_OF_FILE";

        // Milestone 2 Tokens
        case TokenType::OVERLOAD:
            return "OVERLOAD";
        case TokenType::OPERATOR:
            return "OPERATOR";
        case TokenType::ADDRESS_OF:
            return "ADDRESS_OF";
        case TokenType::DEREF:
            return "DEREF";
        case TokenType::MOVE:
            return "MOVE";
        case TokenType::OWNED:
            return "OWNED";
        case TokenType::MUT:
            return "MUT";
        case TokenType::CONST:
            return "CONST";
        case TokenType::DROP:
            return "DROP";
        case TokenType::SCOPE:
            return "SCOPE";

        default:
            return "UNKNOWN_TOKEN";
        }
    }
};

#endif
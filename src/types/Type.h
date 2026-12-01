#ifndef TYPE_H
#define TYPE_H

#include <string>
#include <vector>
#include <memory>
#include <sstream>

struct Value;

enum class TypeKind
{
    ANY,
    ANK,        // long / int64
    POINT,      // double / float64
    BOL,
    SACH,
    NALLA,
    BYTE,       // byte / u8
    INT32,      // int / int32
    FLOAT32,    // float / f32
    CHAR,       // char / akshar
    BYTES,      // bytes / bytearray / kaccha_data
    SET,        // set / jhund
    TUPLE,      // tuple / jodi
    LIST,
    MAP,
    FUNCTION,
    CLASS,
    ENUM,
    POINTER,    // Pointer type: patta[T] / *T
    OVERLOAD,   // Overload set holding candidate FunctionTypes
    OPTION,     // Option[T]
    RESULT,     // Result[T, E]
    TYPE_PARAM, // Generic type parameter T
    GENERIC_INSTANCE // Generic class/type instance Dabba[ank]
};

class PointerType;

class Type : public std::enable_shared_from_this<Type>
{
public:
    TypeKind kind;
    std::string name;                                  // For CLASS, ENUM, or custom alias
    std::shared_ptr<Type> elementType;                 // For LIST, SET, or POINTER (pointee)
    std::shared_ptr<Type> keyType;                     // For MAP
    std::shared_ptr<Type> valueType;                   // For MAP
    std::vector<std::shared_ptr<Type>> paramTypes;     // For FUNCTION or TUPLE
    std::shared_ptr<Type> returnType;                  // For FUNCTION
    bool isMut = false;                                // For POINTER (mutability)
    std::vector<std::shared_ptr<Type>> overloads;      // For OVERLOAD
    size_t minArity = 0;                               // For FUNCTION
    size_t maxArity = 0;                               // For FUNCTION
    bool isVariadic = false;                           // For FUNCTION
    bool isOverload = false;                           // For FUNCTION
    bool isConst = false;
    std::vector<std::shared_ptr<Type>> typeArgs;       // For GENERIC_INSTANCE or generic types

    Type(TypeKind kind, const std::string &name = "")
        : kind(kind), name(name) {}

    virtual ~Type() = default;

    bool isAny() const { return kind == TypeKind::ANY; }
    bool isPointer() const { return kind == TypeKind::POINTER; }
    bool isOverloadKind() const { return kind == TypeKind::OVERLOAD; }

    virtual std::shared_ptr<Type> getPointee() const { return elementType; }
    virtual bool isMutablePointer() const { return isMut; }

    bool isNumeric() const {
        return kind == TypeKind::ANK || kind == TypeKind::POINT ||
               kind == TypeKind::BYTE || kind == TypeKind::INT32 ||
               kind == TypeKind::FLOAT32;
    }

    bool isInteger() const {
        return kind == TypeKind::ANK || kind == TypeKind::BYTE ||
               kind == TypeKind::INT32;
    }

    bool isPrimitive() const {
        return isNumeric() || kind == TypeKind::BOL || kind == TypeKind::SACH ||
               kind == TypeKind::NALLA || kind == TypeKind::CHAR;
    }

    // Factory methods
    static std::shared_ptr<Type> Any() {
        return std::make_shared<Type>(TypeKind::ANY, "any");
    }
    static std::shared_ptr<Type> Ank() {
        return std::make_shared<Type>(TypeKind::ANK, "ank");
    }
    static std::shared_ptr<Type> Point() {
        return std::make_shared<Type>(TypeKind::POINT, "point");
    }
    static std::shared_ptr<Type> Byte() {
        return std::make_shared<Type>(TypeKind::BYTE, "byte");
    }
    static std::shared_ptr<Type> Int32() {
        return std::make_shared<Type>(TypeKind::INT32, "int32");
    }
    static std::shared_ptr<Type> Int64() {
        return std::make_shared<Type>(TypeKind::ANK, "ank");
    }
    static std::shared_ptr<Type> Float32() {
        return std::make_shared<Type>(TypeKind::FLOAT32, "float32");
    }
    static std::shared_ptr<Type> Double() {
        return std::make_shared<Type>(TypeKind::POINT, "point");
    }
    static std::shared_ptr<Type> Char() {
        return std::make_shared<Type>(TypeKind::CHAR, "char");
    }
    static std::shared_ptr<Type> Bytes() {
        return std::make_shared<Type>(TypeKind::BYTES, "bytes");
    }
    static std::shared_ptr<Type> Set(std::shared_ptr<Type> elem = nullptr) {
        auto t = std::make_shared<Type>(TypeKind::SET, "set");
        t->elementType = elem ? elem : Any();
        return t;
    }
    static std::shared_ptr<Type> Tuple(std::vector<std::shared_ptr<Type>> elems = {}) {
        auto t = std::make_shared<Type>(TypeKind::TUPLE, "tuple");
        t->paramTypes = std::move(elems);
        return t;
    }
    static std::shared_ptr<Type> Bol() {
        return std::make_shared<Type>(TypeKind::BOL, "bol");
    }
    static std::shared_ptr<Type> Sach() {
        return std::make_shared<Type>(TypeKind::SACH, "sach");
    }
    static std::shared_ptr<Type> Nalla() {
        return std::make_shared<Type>(TypeKind::NALLA, "nalla");
    }
    static std::shared_ptr<Type> List(std::shared_ptr<Type> elem = nullptr) {
        auto t = std::make_shared<Type>(TypeKind::LIST, "list");
        t->elementType = elem ? elem : Any();
        return t;
    }
    static std::shared_ptr<Type> Map(std::shared_ptr<Type> k = nullptr, std::shared_ptr<Type> v = nullptr) {
        auto t = std::make_shared<Type>(TypeKind::MAP, "map");
        t->keyType = k ? k : Any();
        t->valueType = v ? v : Any();
        return t;
    }
    static std::shared_ptr<Type> Function(
        std::vector<std::shared_ptr<Type>> params,
        std::shared_ptr<Type> ret = nullptr,
        size_t minA = 0,
        size_t maxA = 0,
        bool isVar = false)
    {
        auto t = std::make_shared<Type>(TypeKind::FUNCTION, "jugaad");
        t->paramTypes = std::move(params);
        t->returnType = ret ? ret : Any();
        t->minArity = (minA == 0 && maxA == 0 && !t->paramTypes.empty()) ? t->paramTypes.size() : minA;
        t->maxArity = (minA == 0 && maxA == 0 && !t->paramTypes.empty()) ? t->paramTypes.size() : maxA;
        t->isVariadic = isVar;
        return t;
    }
    static std::shared_ptr<Type> Overload(std::vector<std::shared_ptr<Type>> sigs)
    {
        auto t = std::make_shared<Type>(TypeKind::OVERLOAD, "overload");
        t->overloads = std::move(sigs);
        return t;
    }
    static std::shared_ptr<Type> Class(const std::string &className) {
        return std::make_shared<Type>(TypeKind::CLASS, className);
    }
    static std::shared_ptr<Type> Enum(const std::string &enumName) {
        return std::make_shared<Type>(TypeKind::ENUM, enumName);
    }
    static std::shared_ptr<Type> Option(std::shared_ptr<Type> elem = nullptr) {
        auto t = std::make_shared<Type>(TypeKind::OPTION, "Option");
        t->elementType = elem ? elem : Any();
        return t;
    }
    static std::shared_ptr<Type> Result(std::shared_ptr<Type> okType = nullptr, std::shared_ptr<Type> errType = nullptr) {
        auto t = std::make_shared<Type>(TypeKind::RESULT, "Result");
        t->elementType = okType ? okType : Any();
        t->keyType = errType ? errType : Any();
        return t;
    }
    static std::shared_ptr<Type> TypeParam(const std::string &paramName) {
        return std::make_shared<Type>(TypeKind::TYPE_PARAM, paramName);
    }
    static std::shared_ptr<Type> GenericInstance(const std::string &className, std::vector<std::shared_ptr<Type>> args) {
        auto t = std::make_shared<Type>(TypeKind::GENERIC_INSTANCE, className);
        t->typeArgs = std::move(args);
        return t;
    }
    static std::shared_ptr<Type> fromTypeName(const std::string &name) {
        if (name == "ank" || name == "int" || name == "i64" || name == "long" || name == "bada_ank") return Type::Ank();
        if (name == "int32" || name == "ank32" || name == "i32") return Type::Int32();
        if (name == "byte" || name == "chota_ank" || name == "u8") return Type::Byte();
        if (name == "float32" || name == "f32") return Type::Float32();
        if (name == "point" || name == "float" || name == "double" || name == "f64" || name == "dashamlav") return Type::Point();
        if (name == "char" || name == "akshar") return Type::Char();
        if (name == "bytes" || name == "kaccha_data" || name == "bytearray") return Type::Bytes();
        if (name == "bol" || name == "str" || name == "string" || name == "shabd") return Type::Bol();
        if (name == "sach" || name == "bool" || name == "faisla") return Type::Sach();
        if (name == "nalla" || name == "void" || name == "null") return Type::Nalla();
        if (name == "any") return Type::Any();
        return Type::Class(name);
    }
    static std::shared_ptr<Type> pointer(std::shared_ptr<Type> pointee, bool isMut = false);
    static std::shared_ptr<Type> Pointer(std::shared_ptr<Type> pointee, bool isMut = false);
    static std::shared_ptr<Type> Patta(std::shared_ptr<Type> pointee, bool isMut = false);
    static std::shared_ptr<Type> fromRuntimeValue(const Value &val, int depth = 0);
    static int computeTypeDistance(const std::shared_ptr<Type> &arg, const std::shared_ptr<Type> &param);

    // Numeric rank for automatic widening
    static int numericRank(TypeKind k)
    {
        switch (k)
        {
        case TypeKind::BYTE: return 1;
        case TypeKind::INT32: return 2;
        case TypeKind::ANK: return 3;
        case TypeKind::FLOAT32: return 4;
        case TypeKind::POINT: return 5;
        default: return 0;
        }
    }

    virtual bool equals(const Type &other) const
    {
        if (this == &other) return true;
        if (this->kind != other.kind) return false;

        switch (kind)
        {
        case TypeKind::ANY:
        case TypeKind::ANK:
        case TypeKind::POINT:
        case TypeKind::BOL:
        case TypeKind::SACH:
        case TypeKind::NALLA:
        case TypeKind::BYTE:
        case TypeKind::INT32:
        case TypeKind::FLOAT32:
        case TypeKind::CHAR:
        case TypeKind::BYTES:
            return true;

        case TypeKind::CLASS:
        case TypeKind::ENUM:
            return this->name == other.name;

        case TypeKind::LIST:
        case TypeKind::SET:
        case TypeKind::OPTION:
        case TypeKind::RESULT:
            if (!this->elementType && !other.elementType) return true;
            if (!this->elementType || !other.elementType) return false;
            return this->elementType->equals(*other.elementType);

        case TypeKind::MAP:
        {
            bool kOk = (!this->keyType && !other.keyType) ||
                       (this->keyType && other.keyType && this->keyType->equals(*other.keyType));
            bool vOk = (!this->valueType && !other.valueType) ||
                       (this->valueType && other.valueType && this->valueType->equals(*other.valueType));
            return kOk && vOk;
        }

        case TypeKind::TUPLE:
            if (this->paramTypes.size() != other.paramTypes.size()) return false;
            for (size_t i = 0; i < this->paramTypes.size(); ++i)
            {
                if (!this->paramTypes[i] && !other.paramTypes[i]) continue;
                if (!this->paramTypes[i] || !other.paramTypes[i]) return false;
                if (!this->paramTypes[i]->equals(*other.paramTypes[i])) return false;
            }
            return true;

        case TypeKind::FUNCTION:
        {
            if (this->paramTypes.size() != other.paramTypes.size()) return false;
            for (size_t i = 0; i < this->paramTypes.size(); ++i)
            {
                if (!this->paramTypes[i] && !other.paramTypes[i]) continue;
                if (!this->paramTypes[i] || !other.paramTypes[i]) return false;
                if (!this->paramTypes[i]->equals(*other.paramTypes[i])) return false;
            }
            if (!this->returnType && !other.returnType) return true;
            if (!this->returnType || !other.returnType) return false;
            return this->returnType->equals(*other.returnType);
        }

        case TypeKind::POINTER:
            if (this->isMut != other.isMut) return false;
            if (!this->elementType && !other.elementType) return true;
            if (!this->elementType || !other.elementType) return false;
            return this->elementType->equals(*other.elementType);

        case TypeKind::OVERLOAD:
            if (this->overloads.size() != other.overloads.size()) return false;
            for (size_t i = 0; i < this->overloads.size(); ++i)
            {
                if (!this->overloads[i] && !other.overloads[i]) continue;
                if (!this->overloads[i] || !other.overloads[i]) return false;
                if (!this->overloads[i]->equals(*other.overloads[i])) return false;
            }
            return true;

        case TypeKind::TYPE_PARAM:
            return this->name == other.name;

        case TypeKind::GENERIC_INSTANCE:
            if (this->name != other.name || this->typeArgs.size() != other.typeArgs.size()) return false;
            for (size_t i = 0; i < this->typeArgs.size(); ++i)
            {
                if (!this->typeArgs[i] && !other.typeArgs[i]) continue;
                if (!this->typeArgs[i] || !other.typeArgs[i]) return false;
                if (!this->typeArgs[i]->equals(*other.typeArgs[i])) return false;
            }
            return true;
        }
        return false;
    }

    bool operator==(const Type &other) const { return equals(other); }
    bool operator!=(const Type &other) const { return !equals(other); }

    // Assignability check: can `this` (source) be assigned to `target`?
    virtual bool isAssignableTo(const Type &target) const
    {
        // Dynamic escape hatch: `any` or type parameter `T` can receive or be assigned to anything
        if (this->isAny() || target.isAny() || target.kind == TypeKind::TYPE_PARAM || this->kind == TypeKind::TYPE_PARAM)
        {
            return true;
        }

        // Nullable reference types: `nalla` can be assigned to object, list, map, set, tuple, bytes, pointer, or nalla
        if (this->kind == TypeKind::NALLA)
        {
            return target.kind == TypeKind::NALLA ||
                   target.kind == TypeKind::CLASS ||
                   target.kind == TypeKind::LIST ||
                   target.kind == TypeKind::MAP ||
                   target.kind == TypeKind::SET ||
                   target.kind == TypeKind::TUPLE ||
                   target.kind == TypeKind::BYTES ||
                   target.kind == TypeKind::POINTER;
        }

        // Numeric widening: BYTE -> INT32 -> ANK -> FLOAT32 -> POINT
        if (this->isNumeric() && target.isNumeric())
        {
            int rSrc = numericRank(this->kind);
            int rDst = numericRank(target.kind);
            if (rSrc > 0 && rDst > 0 && rSrc <= rDst)
            {
                return true;
            }
        }

        // Char assignable to Bol (string)
        if (this->kind == TypeKind::CHAR && target.kind == TypeKind::BOL)
        {
            return true;
        }

        // Pointer assignability
        if (this->kind == TypeKind::POINTER && target.kind == TypeKind::POINTER)
        {
            if (!this->isMut && target.isMut)
            {
                return false;
            }
            if (!this->elementType || !target.elementType) return true;
            if (target.isMut)
            {
                return this->elementType->equals(*target.elementType);
            }
            return this->elementType->equals(*target.elementType) ||
                   this->elementType->isAssignableTo(*target.elementType);
        }

        // Borrowing a value or class instance into a non-mutable pointer: T -> patta[T]
        if (target.kind == TypeKind::POINTER && !target.isMut)
        {
            if (!target.elementType || target.elementType->isAny()) return true;
            if (this->equals(*target.elementType) || this->isAssignableTo(*target.elementType))
            {
                return true;
            }
        }

        // If kinds match:
        if (this->kind == target.kind)
        {
            if (this->kind == TypeKind::CLASS || this->kind == TypeKind::ENUM)
            {
                return this->name.empty() || target.name.empty() || this->name == target.name;
            }
            if (this->kind == TypeKind::LIST || this->kind == TypeKind::SET ||
                this->kind == TypeKind::OPTION || this->kind == TypeKind::RESULT)
            {
                if (!this->elementType || !target.elementType) return true;
                return this->elementType->isAssignableTo(*target.elementType);
            }
            if (this->kind == TypeKind::TUPLE)
            {
                if (this->paramTypes.empty() || target.paramTypes.empty()) return true;
                if (this->paramTypes.size() != target.paramTypes.size()) return false;
                for (size_t i = 0; i < this->paramTypes.size(); ++i)
                {
                    if (!this->paramTypes[i]->isAssignableTo(*target.paramTypes[i])) return false;
                }
                return true;
            }
            if (this->kind == TypeKind::MAP)
            {
                bool kOk = (!this->keyType || !target.keyType) ? true : this->keyType->isAssignableTo(*target.keyType);
                bool vOk = (!this->valueType || !target.valueType) ? true : this->valueType->isAssignableTo(*target.valueType);
                return kOk && vOk;
            }
            if (this->kind == TypeKind::TYPE_PARAM)
            {
                return this->name == target.name;
            }
            if (this->kind == TypeKind::GENERIC_INSTANCE)
            {
                if (target.kind == TypeKind::ANY) return true;
                if (target.kind != TypeKind::GENERIC_INSTANCE || this->name != target.name || this->typeArgs.size() != target.typeArgs.size()) return false;
                for (size_t i = 0; i < this->typeArgs.size(); ++i) {
                    if (!this->typeArgs[i]->isAssignableTo(*target.typeArgs[i])) return false;
                }
                return true;
            }
            if (this->kind == TypeKind::FUNCTION)
            {
                if (this->paramTypes.size() != target.paramTypes.size())
                {
                    return false;
                }
                for (size_t i = 0; i < this->paramTypes.size(); ++i)
                {
                    // Parameters are checked for compatibility
                    if (!target.paramTypes[i]->isAssignableTo(*this->paramTypes[i]))
                    {
                        return false;
                    }
                }
                if (this->returnType && target.returnType)
                {
                    return this->returnType->isAssignableTo(*target.returnType);
                }
                return true;
            }
            return true;
        }

        return false;
    }

    virtual std::string toString() const
    {
        switch (kind)
        {
        case TypeKind::ANY:
            return "any";
        case TypeKind::ANK:
            return "ank";
        case TypeKind::POINT:
            return "point";
        case TypeKind::BYTE:
            return "byte";
        case TypeKind::INT32:
            return "int32";
        case TypeKind::FLOAT32:
            return "float32";
        case TypeKind::CHAR:
            return "char";
        case TypeKind::BYTES:
            return "bytes";
        case TypeKind::BOL:
            return "bol";
        case TypeKind::SACH:
            return "sach";
        case TypeKind::NALLA:
            return "nalla";
        case TypeKind::CLASS:
            return name.empty() ? "object" : name;
        case TypeKind::ENUM:
            return name.empty() ? "avtar" : name;
        case TypeKind::LIST:
            return "list[" + (elementType ? elementType->toString() : "any") + "]";
        case TypeKind::SET:
            return "set[" + (elementType ? elementType->toString() : "any") + "]";
        case TypeKind::OPTION:
            return "Option[" + (elementType ? elementType->toString() : "any") + "]";
        case TypeKind::RESULT:
            return "Result[" + (elementType ? elementType->toString() : "any") + "]";
        case TypeKind::TUPLE:
        {
            if (paramTypes.empty()) return "tuple";
            std::string res = "tuple[";
            for (size_t i = 0; i < paramTypes.size(); ++i)
            {
                if (i > 0) res += ", ";
                res += paramTypes[i] ? paramTypes[i]->toString() : "any";
            }
            res += "]";
            return res;
        }
        case TypeKind::MAP:
            return "map[" + (keyType ? keyType->toString() : "any") + ", " +
                   (valueType ? valueType->toString() : "any") + "]";
        case TypeKind::FUNCTION:
        {
            std::string res = "jugaad(";
            for (size_t i = 0; i < paramTypes.size(); ++i)
            {
                if (i > 0) res += ", ";
                res += paramTypes[i] ? paramTypes[i]->toString() : "any";
            }
            res += ") -> " + (returnType ? returnType->toString() : "any");
            return res;
        }
        case TypeKind::POINTER:
            return "patta[" + std::string(isMut ? "badal " : "") +
                   (elementType ? elementType->toString() : "any") + "]";
        case TypeKind::OVERLOAD:
        {
            std::string res = "overload<";
            for (size_t i = 0; i < overloads.size(); ++i)
            {
                if (i > 0) res += " | ";
                res += overloads[i] ? overloads[i]->toString() : "any";
            }
            res += ">";
            return res;
        }
        case TypeKind::TYPE_PARAM:
            return name;
        case TypeKind::GENERIC_INSTANCE:
        {
            std::string res = name + "[";
            for (size_t i = 0; i < typeArgs.size(); ++i)
            {
                if (i > 0) res += ", ";
                res += typeArgs[i] ? typeArgs[i]->toString() : "any";
            }
            res += "]";
            return res;
        }
        }
        return "any";
    }
};

class PointerType : public Type
{
public:
    std::shared_ptr<Type> pointeeType;

    PointerType(std::shared_ptr<Type> pointee = nullptr, bool isMut = false)
        : Type(TypeKind::POINTER, "patta"),
          pointeeType(pointee ? pointee : Type::Any())
    {
        this->elementType = this->pointeeType;
        this->isMut = isMut;
    }

    std::shared_ptr<Type> getPointee() const override
    {
        return pointeeType;
    }

    bool isMutablePointer() const override
    {
        return isMut;
    }

    bool equals(const Type &other) const override
    {
        if (this == &other) return true;
        if (other.kind != TypeKind::POINTER) return false;
        const auto *otherPtr = dynamic_cast<const PointerType *>(&other);
        if (!otherPtr)
        {
            return this->isMut == other.isMut &&
                   ((!this->pointeeType && !other.elementType) ||
                    (this->pointeeType && other.elementType && this->pointeeType->equals(*other.elementType)));
        }
        if (this->isMut != otherPtr->isMut) return false;
        if (!this->pointeeType && !otherPtr->pointeeType) return true;
        if (!this->pointeeType || !otherPtr->pointeeType) return false;
        return this->pointeeType->equals(*otherPtr->pointeeType);
    }

    bool isAssignableTo(const Type &target) const override
    {
        if (this->isAny() || target.isAny())
        {
            return true;
        }

        if (target.kind != TypeKind::POINTER)
        {
            return false;
        }

        const auto *targetPtr = dynamic_cast<const PointerType *>(&target);
        bool targetIsMut = targetPtr ? targetPtr->isMut : target.isMut;
        const std::shared_ptr<Type> &targetPointee = targetPtr ? targetPtr->pointeeType : target.elementType;

        if (targetIsMut && !this->isMut)
        {
            return false;
        }

        if (!this->pointeeType || !targetPointee)
        {
            return true;
        }

        if (this->pointeeType->isAny() || targetPointee->isAny())
        {
            return true;
        }

        if (targetIsMut)
        {
            return this->pointeeType->equals(*targetPointee);
        }

        return this->pointeeType->equals(*targetPointee) ||
               this->pointeeType->isAssignableTo(*targetPointee);
    }

    std::string toString() const override
    {
        std::string inner = pointeeType ? pointeeType->toString() : "any";
        if (isMut)
        {
            return "patta[badal " + inner + "]";
        }
        return "patta[" + inner + "]";
    }
};

inline std::shared_ptr<Type> Type::pointer(std::shared_ptr<Type> pointee, bool isMut)
{
    return std::make_shared<PointerType>(pointee, isMut);
}

inline std::shared_ptr<Type> Type::Pointer(std::shared_ptr<Type> pointee, bool isMut)
{
    return pointer(pointee, isMut);
}

inline std::shared_ptr<Type> Type::Patta(std::shared_ptr<Type> pointee, bool isMut)
{
    return pointer(pointee, isMut);
}

#endif

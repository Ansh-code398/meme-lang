#include "TypeChecker.h"
#include "../interpreter/Value.h"
#include "../interpreter/Class.h"
#include "../interpreter/Environment.h"
#include <stdexcept>

// ==========================================
// TypeEnvironment Implementation
// ==========================================

TypeEnvironment::TypeEnvironment(std::shared_ptr<TypeEnvironment> enclosing)
    : enclosing(enclosing) {}

void TypeEnvironment::define(const std::string &name, std::shared_ptr<Type> type, bool isExplicit, bool isConst)
{
    bindings[name] = TypeSymbol{type, isExplicit, isConst, {type}};
}

void TypeEnvironment::defineOverload(const std::string &name, std::shared_ptr<Type> fnType)
{
    auto it = bindings.find(name);
    if (it != bindings.end())
    {
        it->second.overloads.push_back(fnType);
        if (it->second.type && it->second.type->kind == TypeKind::OVERLOAD)
        {
            it->second.type->overloads.push_back(fnType);
        }
        else
        {
            it->second.type = Type::Overload(it->second.overloads);
        }
    }
    else
    {
        bindings[name] = TypeSymbol{Type::Overload({fnType}), true, false, {fnType}};
    }
}

bool TypeEnvironment::assign(const std::string &name, std::shared_ptr<Type> type, int line)
{
    auto it = bindings.find(name);
    if (it != bindings.end())
    {
        if (it->second.isConst)
        {
            throw std::runtime_error("Line " + std::to_string(line) +
                ": Shanti gadadhari Bheem! Constant / atal variable '" + name + "' ko modify nahi kar sakte!");
        }
        if (it->second.isExplicit)
        {
            if (!type->isAssignableTo(*it->second.type))
            {
                throw std::runtime_error("Line " + std::to_string(line) + ": Aukaat ke bahar! Variable '" + name +
                                         "' ka type '" + it->second.type->toString() +
                                         "' hai, par tumne '" + type->toString() + "' pakda diya!");
            }
        }
        else
        {
            // Untyped variable reassignment: dynamically update inferred type
            it->second.type = type;
        }
        return true;
    }

    if (enclosing)
    {
        return enclosing->assign(name, type, line);
    }

    return false;
}

std::shared_ptr<TypeSymbol> TypeEnvironment::lookup(const std::string &name)
{
    auto it = bindings.find(name);
    if (it != bindings.end())
    {
        return std::make_shared<TypeSymbol>(it->second);
    }
    if (enclosing)
    {
        return enclosing->lookup(name);
    }
    return nullptr;
}

bool TypeEnvironment::hasBinding(const std::string &name) const
{
    return bindings.find(name) != bindings.end();
}

// ==========================================
// TypeChecker Implementation
// ==========================================

TypeChecker::TypeChecker()
{
    globals = std::make_shared<TypeEnvironment>();
    initGlobals();
}

void TypeChecker::initGlobals()
{
    // Conversion built-ins
    globals->define("ank", Type::Function({Type::Any()}, Type::Ank()), true);
    globals->define("sankhya", Type::Function({Type::Any()}, Type::Ank()), true);
    globals->define("int", Type::Function({Type::Any()}, Type::Ank()), true);
    globals->define("int32", Type::Function({Type::Any()}, Type::Int32()), true);
    globals->define("ank32", Type::Function({Type::Any()}, Type::Int32()), true);
    globals->define("i32", Type::Function({Type::Any()}, Type::Int32()), true);
    globals->define("byte", Type::Function({Type::Any()}, Type::Byte()), true);
    globals->define("chota_ank", Type::Function({Type::Any()}, Type::Byte()), true);
    globals->define("u8", Type::Function({Type::Any()}, Type::Byte()), true);
    globals->define("long", Type::Function({Type::Any()}, Type::Ank()), true);
    globals->define("bada_ank", Type::Function({Type::Any()}, Type::Ank()), true);
    globals->define("point", Type::Function({Type::Any()}, Type::Point()), true);
    globals->define("dashamlav", Type::Function({Type::Any()}, Type::Point()), true);
    globals->define("float", Type::Function({Type::Any()}, Type::Point()), true);
    globals->define("float32", Type::Function({Type::Any()}, Type::Float32()), true);
    globals->define("f32", Type::Function({Type::Any()}, Type::Float32()), true);
    globals->define("double", Type::Function({Type::Any()}, Type::Point()), true);
    globals->define("char", Type::Function({Type::Any()}, Type::Char()), true);
    globals->define("akshar", Type::Function({Type::Any()}, Type::Char()), true);
    globals->define("bytes", Type::Function({Type::Any()}, Type::Bytes()), true);
    globals->define("kaccha_data", Type::Function({Type::Any()}, Type::Bytes()), true);
    globals->define("set", Type::Function({Type::Any()}, Type::Set(Type::Any())), true);
    globals->define("jhund", Type::Function({Type::Any()}, Type::Set(Type::Any())), true);
    globals->define("tuple", Type::Function({Type::Any()}, Type::Tuple()), true);
    globals->define("jodi", Type::Function({Type::Any()}, Type::Tuple()), true);
    globals->define("bol", Type::Function({Type::Any()}, Type::Bol()), true);
    globals->define("shabd", Type::Function({Type::Any()}, Type::Bol()), true);
    globals->define("string", Type::Function({Type::Any()}, Type::Bol()), true);
    globals->define("str", Type::Function({Type::Any()}, Type::Bol()), true);
    globals->define("sach", Type::Function({Type::Any()}, Type::Sach()), true);
    globals->define("faisla", Type::Function({Type::Any()}, Type::Sach()), true);
    globals->define("type", Type::Function({Type::Any()}, Type::Bol()), true);
    globals->define("kism", Type::Function({Type::Any()}, Type::Bol()), true);

    // Collection built-ins
    globals->define("size", Type::Function({Type::Any()}, Type::Ank()), true);
    globals->define("lambai", Type::Function({Type::Any()}, Type::Ank()), true);
    globals->define("push", Type::Function({Type::Any(), Type::Any()}, Type::Any()), true);
    globals->define("daal", Type::Function({Type::Any(), Type::Any()}, Type::Any()), true);
    globals->define("pop", Type::Function({Type::Any()}, Type::Any()), true);
    globals->define("nikal", Type::Function({Type::Any()}, Type::Any()), true);
    globals->define("keys", Type::Function({Type::Any()}, Type::List(Type::Any())), true);
    globals->define("chabiya", Type::Function({Type::Any()}, Type::List(Type::Any())), true);
    globals->define("values", Type::Function({Type::Any()}, Type::List(Type::Any())), true);
    globals->define("kimatein", Type::Function({Type::Any()}, Type::List(Type::Any())), true);
    globals->define("clear", Type::Function({Type::Any()}, Type::Nalla()), true);
    globals->define("khali_kar", Type::Function({Type::Any()}, Type::Nalla()), true);
    globals->define("clone", Type::Function({Type::Any()}, Type::Any()), true);
    globals->define("nakal", Type::Function({Type::Any()}, Type::Any()), true);
    globals->define("has_key", Type::Function({Type::Any(), Type::Any()}, Type::Sach()), true);
    globals->define("hai_kya", Type::Function({Type::Any(), Type::Any()}, Type::Sach()), true);

    // I/O & Reflection
    globals->define("pooch", Type::Function({}, Type::Bol()), true);
    globals->define("kundli", Type::Function({Type::Any()}, Type::Map(Type::Bol(), Type::Any())), true);
    globals->define("chala_de", Type::Function({Type::Any(), Type::Bol(), Type::Any()}, Type::Any()), true);

    // Math built-ins
    globals->define("abs", Type::Function({Type::Any()}, Type::Point()), true);
    globals->define("floor", Type::Function({Type::Any()}, Type::Ank()), true);
    globals->define("ceil", Type::Function({Type::Any()}, Type::Ank()), true);
    globals->define("sqrt", Type::Function({Type::Any()}, Type::Point()), true);
    globals->define("round", Type::Function({Type::Any()}, Type::Ank()), true);
    globals->define("min", Type::Function({Type::Any(), Type::Any()}, Type::Point()), true);
    globals->define("max", Type::Function({Type::Any(), Type::Any()}, Type::Point()), true);
    globals->define("pow", Type::Function({Type::Any(), Type::Any()}, Type::Point()), true);

    // Bitwise built-ins
    globals->define("band", Type::Function({Type::Any(), Type::Any()}, Type::Ank()), true);
    globals->define("bor", Type::Function({Type::Any(), Type::Any()}, Type::Ank()), true);
    globals->define("bxor", Type::Function({Type::Any(), Type::Any()}, Type::Ank()), true);
    globals->define("bnot", Type::Function({Type::Any()}, Type::Ank()), true);
    globals->define("bshl", Type::Function({Type::Any(), Type::Any()}, Type::Ank()), true);
    globals->define("bshr", Type::Function({Type::Any(), Type::Any()}, Type::Ank()), true);
    globals->define("from_hex", Type::Function({Type::Bol()}, Type::Bytes()), true);

    // Itertools & Assert built-ins
    globals->define("range", Type::Function({Type::Any()}, Type::List(Type::Ank())), true);
    globals->define("zip", Type::Function({Type::Any()}, Type::List(Type::Tuple())), true);
    globals->define("enumerate", Type::Function({Type::Any()}, Type::List(Type::Tuple())), true);
    globals->define("assert", Type::Function({Type::Any()}, Type::Sach()), true);
    globals->define("assert_eq", Type::Function({Type::Any(), Type::Any()}, Type::Sach()), true);
    globals->define("assert_ne", Type::Function({Type::Any(), Type::Any()}, Type::Sach()), true);
    globals->define("assert_throws", Type::Function({Type::Any()}, Type::Sach()), true);

    // Preinstalled Standard Library Modules
    auto modType = Type::Map(Type::Bol(), Type::Any());
    globals->define("math", modType, true);
    globals->define("hisab", modType, true);
    globals->define("random", modType, true);
    globals->define("tukka", modType, true);
    globals->define("statistics", modType, true);
    globals->define("stats", modType, true);
    globals->define("aankde", modType, true);
    globals->define("crypto", modType, true);
    globals->define("hashlib", modType, true);
    globals->define("gupt", modType, true);
    globals->define("regex", modType, true);
    globals->define("re", modType, true);
    globals->define("dhundo", modType, true);
    globals->define("datetime", modType, true);
    globals->define("waqt", modType, true);
    globals->define("time", modType, true);
    globals->define("itertools", modType, true);
    globals->define("jugaad_tools", modType, true);
    globals->define("collections", modType, true);
    globals->define("mandali", modType, true);
    globals->define("csv", modType, true);
    globals->define("test", modType, true);
    globals->define("pariksha", modType, true);
    globals->define("json", modType, true);
    globals->define("file", modType, true);
    globals->define("fs", modType, true);
    globals->define("rasta", modType, true);
    globals->define("path", modType, true);
    globals->define("Vaada", modType, true);
    globals->define("Promise", modType, true);
    globals->define("dhaga", modType, true);
    globals->define("thread", modType, true);
    globals->define("kaamgar", modType, true);
    globals->define("mp", modType, true);
    globals->define("jaal", modType, true);
    globals->define("http", modType, true);
    globals->define("dhaba", modType, true);
    globals->define("server", modType, true);
    globals->define("api", modType, true);
    globals->define("express", modType, true);
    globals->define("elysia", modType, true);
    globals->define("Elysia", modType, true);
    globals->define("t", modType, true);
    globals->define("schema", modType, true);
    globals->define("nirmaan", modType, true);
    globals->define("fetch", Type::Function({Type::Any()}, Type::Any()), true);
}

void TypeChecker::check(const std::vector<std::unique_ptr<Stmt>> &statements)
{
    for (const auto &stmt : statements)
    {
        if (collectingDiagnostics)
        {
            try
            {
                checkStmt(stmt.get(), globals);
            }
            catch (const std::exception &e)
            {
                Diagnostic diag;
                diag.range = stmt ? stmt->range : SourceRange();
                diag.message = e.what();
                diag.severity = Diagnostic::Error;

                std::string msg = e.what();
                if (msg.rfind("Line ", 0) == 0)
                {
                    size_t colon = msg.find(':');
                    if (colon != std::string::npos)
                    {
                        try
                        {
                            int l = std::stoi(msg.substr(5, colon - 5));
                            diag.range.startLine = l;
                            diag.range.endLine = l;
                        }
                        catch (...) {}
                    }
                }
                diagnostics.push_back(diag);
            }
        }
        else
        {
            checkStmt(stmt.get(), globals);
        }
    }
}

bool TypeChecker::isLValue(const Expr *expr)
{
    if (!expr) return false;
    if (dynamic_cast<const IdentifierExpr *>(expr)) return true;
    if (dynamic_cast<const GetExpr *>(expr)) return true;
    if (dynamic_cast<const IndexExpr *>(expr)) return true;
    if (dynamic_cast<const DerefExpr *>(expr)) return true;
    return false;
}

int Type::computeTypeDistance(const std::shared_ptr<Type> &arg, const std::shared_ptr<Type> &param)
{
    if (!arg || !param) return 0;

    // Generic / dynamic match: any / sab_kuch -> score 2
    if (param->isAny() || arg->isAny())
    {
        if (param->isAny() && arg->isAny()) return 0;
        return 2;
    }

    // Exact match -> score 0
    if (arg->kind == param->kind)
    {
        if (arg->kind == TypeKind::CLASS || arg->kind == TypeKind::ENUM)
        {
            if (arg->name == param->name) return 0;
            return 1;
        }
        if (arg->kind == TypeKind::POINTER)
        {
            if (arg->isMut == param->isMut)
            {
                if (!arg->elementType || !param->elementType) return 0;
                return computeTypeDistance(arg->elementType, param->elementType);
            }
            if (arg->isMut && !param->isMut)
            {
                int pDist = (!arg->elementType || !param->elementType) ? 0 : computeTypeDistance(arg->elementType, param->elementType);
                return 1 + pDist;
            }
            return 1;
        }
        if (arg->kind == TypeKind::LIST || arg->kind == TypeKind::SET)
        {
            if (!arg->elementType || !param->elementType) return 0;
            return computeTypeDistance(arg->elementType, param->elementType);
        }
        if (arg->kind == TypeKind::MAP)
        {
            int kd = (!arg->keyType || !param->keyType) ? 0 : computeTypeDistance(arg->keyType, param->keyType);
            int vd = (!arg->valueType || !param->valueType) ? 0 : computeTypeDistance(arg->valueType, param->valueType);
            return kd + vd;
        }
        return 0;
    }

    // Subtype / widening match -> score 1
    if (arg->isNumeric() && param->isNumeric())
    {
        int rSrc = Type::numericRank(arg->kind);
        int rDst = Type::numericRank(param->kind);
        if (rSrc > 0 && rDst > 0 && rSrc < rDst)
        {
            return 1;
        }
    }

    if (arg->kind == TypeKind::NALLA)
    {
        return 1;
    }

    if (arg->kind == TypeKind::CHAR && param->kind == TypeKind::BOL)
    {
        return 1;
    }

    return 1;
}

int TypeChecker::computeTypeDistance(const std::shared_ptr<Type> &arg, const std::shared_ptr<Type> &param)
{
    return Type::computeTypeDistance(arg, param);
}

std::shared_ptr<Type> Type::fromRuntimeValue(const Value &val, int depth)
{
    Value v = val.deref();
    if (v.isNil())
    {
        return Type::Nalla();
    }
    if (v.isBool())
    {
        return Type::Sach();
    }
    if (v.isInt64())
    {
        return Type::Ank();
    }
    if (v.isInt32())
    {
        return Type::Int32();
    }
    if (v.isByte())
    {
        return Type::Byte();
    }
    if (v.isDouble())
    {
        return Type::Point();
    }
    if (v.isFloat())
    {
        return Type::Float32();
    }
    if (v.isChar())
    {
        return Type::Char();
    }
    if (v.isString())
    {
        return Type::Bol();
    }
    if (v.isPointer())
    {
        auto ptr = v.asPointer();
        std::shared_ptr<Type> pointee = Type::Any();
        if (ptr && depth < 5)
        {
            if (ptr->rawAddress)
            {
                pointee = fromRuntimeValue(*ptr->rawAddress, depth + 1);
            }
            else if (ptr->env && !ptr->varName.empty())
            {
                auto slot = ptr->env->findSlot(ptr->varName);
                if (slot && !slot->value.isNil())
                {
                    pointee = fromRuntimeValue(slot->value, depth + 1);
                }
            }
            else if (ptr->instance && !ptr->fieldName.empty())
            {
                try
                {
                    Value fVal = ptr->instance->get(ptr->fieldName);
                    pointee = fromRuntimeValue(fVal, depth + 1);
                }
                catch (...)
                {
                }
            }
        }
        return Type::Pointer(pointee, ptr ? ptr->isMut : false);
    }
    if (v.isInstance())
    {
        auto inst = v.getInstance();
        return Type::Class(inst && inst->getClass() ? inst->getClass()->getName() : "object");
    }
    if (v.isList())
    {
        auto l = v.getList();
        std::shared_ptr<Type> elem = Type::Any();
        if (l && !l->elements.empty() && depth < 5)
        {
            elem = fromRuntimeValue(l->elements[0], depth + 1);
        }
        return Type::List(elem);
    }
    if (v.isMap())
    {
        return Type::Map(Type::Any(), Type::Any());
    }
    if (v.isBytes())
    {
        return Type::Bytes();
    }
    if (v.isSet())
    {
        return Type::Set(Type::Any());
    }
    if (v.isTuple())
    {
        return Type::Tuple();
    }
    if (v.isCallable())
    {
        return Type::Function({}, Type::Any());
    }
    return Type::Any();
}

std::shared_ptr<Type> TypeChecker::resolveOverload(
    const std::vector<std::shared_ptr<Type>> &candidates,
    const std::vector<std::shared_ptr<Type>> &argTypes,
    const std::string &funcName,
    int line)
{
    // Step 1: Arity filter
    std::vector<std::shared_ptr<Type>> arityMatches;
    size_t numArgs = argTypes.size();
    for (const auto &cand : candidates)
    {
        if (!cand) continue;
        size_t minA = cand->minArity;
        size_t maxA = cand->maxArity;
        if (minA == 0 && maxA == 0 && !cand->paramTypes.empty())
        {
            minA = cand->paramTypes.size();
            maxA = cand->paramTypes.size();
        }
        if (cand->isVariadic)
        {
            if (numArgs >= minA) arityMatches.push_back(cand);
        }
        else
        {
            if (numArgs >= minA && numArgs <= maxA) arityMatches.push_back(cand);
        }
    }

    if (arityMatches.empty())
    {
        throw std::runtime_error("Line " + std::to_string(line) +
            ": Aukaat ke bahar! Jugaad '" + funcName +
            "' ke liye koi matching overload nahi mila (argument count mismatch)!");
    }

    // Step 2: Compatibility filter
    struct ScoredCandidate {
        std::shared_ptr<Type> fn;
        int score = 0;
    };
    std::vector<ScoredCandidate> compatibleCandidates;

    for (const auto &cand : arityMatches)
    {
        bool compatible = true;
        int totalScore = 0;

        for (size_t i = 0; i < numArgs; ++i)
        {
            std::shared_ptr<Type> paramType = Type::Any();
            if (i < cand->paramTypes.size())
            {
                paramType = cand->paramTypes[i];
            }
            else if (cand->isVariadic && !cand->paramTypes.empty())
            {
                paramType = cand->paramTypes.back();
            }

            auto argType = argTypes[i];
            if (!argType) argType = Type::Any();
            if (!paramType) paramType = Type::Any();

            if (!argType->isAssignableTo(*paramType))
            {
                compatible = false;
                break;
            }

            int dist = computeTypeDistance(argType, paramType);
            totalScore += dist;
        }

        if (compatible)
        {
            compatibleCandidates.push_back({cand, totalScore});
        }
    }

    if (compatibleCandidates.empty())
    {
        throw std::runtime_error("Line " + std::to_string(line) +
            ": Aukaat ke bahar! Jugaad '" + funcName +
            "' ke liye koi matching overload nahi mila!");
    }

    // Step 3 & 4: Minimum total score wins, tie -> ambiguous
    int minScore = compatibleCandidates[0].score;
    for (const auto &sc : compatibleCandidates)
    {
        if (sc.score < minScore) minScore = sc.score;
    }

    std::vector<std::shared_ptr<Type>> bestCandidates;
    for (const auto &sc : compatibleCandidates)
    {
        if (sc.score == minScore) bestCandidates.push_back(sc.fn);
    }

    if (bestCandidates.size() > 1)
    {
        throw std::runtime_error("Line " + std::to_string(line) +
            ": Confuse kar diya! Jugaad '" + funcName +
            "' ke overloads mein tie ho gaya!");
    }

    auto winner = bestCandidates[0];
    return winner->returnType ? winner->returnType : Type::Any();
}

void TypeChecker::checkStmt(const Stmt *stmt, std::shared_ptr<TypeEnvironment> env)
{
    if (!stmt) return;

    if (auto *v = dynamic_cast<const VarDeclStmt *>(stmt))
    {
        if (v->initializer)
        {
            auto initType = checkExpr(v->initializer.get(), env);
            if (v->typeAnnotation && !v->typeAnnotation->isAny())
            {
                if (!initType->isAssignableTo(*v->typeAnnotation))
                {
                    throw std::runtime_error("Line " + std::to_string(v->line) + ": Aukaat ke bahar! Variable '" +
                                             v->name + "' ka type '" + v->typeAnnotation->toString() +
                                             "' hai, par tumne '" + initType->toString() + "' pakda diya!");
                }
                env->define(v->name, v->typeAnnotation, true, v->isConst);
            }
            else
            {
                // Inferred type, but dynamically reassignable
                env->define(v->name, initType, false, v->isConst);
            }
        }
        else
        {
            if (v->typeAnnotation)
            {
                env->define(v->name, v->typeAnnotation, true, v->isConst);
            }
            else
            {
                env->define(v->name, Type::Any(), false, v->isConst);
            }
        }
        return;
    }

    if (auto *ads = dynamic_cast<const ArrayDestructureStmt *>(stmt))
    {
        if (ads->initializer)
        {
            checkExpr(ads->initializer.get(), env);
        }
        for (const auto &item : ads->items)
        {
            env->define(item.name, Type::Any(), false);
        }
        return;
    }

    if (auto *mds = dynamic_cast<const MapDestructureStmt *>(stmt))
    {
        if (mds->initializer)
        {
            checkExpr(mds->initializer.get(), env);
        }
        for (const auto &k : mds->keys)
        {
            env->define(k, Type::Any(), false);
        }
        return;
    }

    if (auto *e = dynamic_cast<const ExprStmt *>(stmt))
    {
        checkExpr(e->expression.get(), env);
        return;
    }

    if (auto *p = dynamic_cast<const PrintStmt *>(stmt))
    {
        for (const auto &arg : p->args)
        {
            checkExpr(arg.get(), env);
        }
        if (p->endExpr) checkExpr(p->endExpr.get(), env);
        if (p->sepExpr) checkExpr(p->sepExpr.get(), env);
        if (p->styleExpr) checkExpr(p->styleExpr.get(), env);
        return;
    }

    if (auto *b = dynamic_cast<const BlockStmt *>(stmt))
    {
        auto blockEnv = std::make_shared<TypeEnvironment>(env);
        for (const auto &s : b->statements)
        {
            checkStmt(s.get(), blockEnv);
        }
        return;
    }

    if (auto *i = dynamic_cast<const IfStmt *>(stmt))
    {
        checkExpr(i->condition.get(), env);
        checkStmt(i->thenBranch.get(), env);
        if (i->elseBranch)
        {
            checkStmt(i->elseBranch.get(), env);
        }
        return;
    }

    if (auto *w = dynamic_cast<const WhileStmt *>(stmt))
    {
        checkExpr(w->condition.get(), env);
        checkStmt(w->body.get(), env);
        return;
    }

    if (auto *g = dynamic_cast<const GhoomStmt *>(stmt))
    {
        if (g->start) checkExpr(g->start.get(), env);
        if (g->end) checkExpr(g->end.get(), env);
        if (g->step) checkExpr(g->step.get(), env);
        auto loopEnv = std::make_shared<TypeEnvironment>(env);
        loopEnv->define(g->varName, Type::Ank(), true);
        checkStmt(g->body.get(), loopEnv);
        return;
    }

    if (auto *gm = dynamic_cast<const GhumaMeinStmt *>(stmt))
    {
        auto collType = checkExpr(gm->collection.get(), env);
        auto loopEnv = std::make_shared<TypeEnvironment>(env);
        std::shared_ptr<Type> elemType = (collType->kind == TypeKind::LIST && collType->elementType)
                                             ? collType->elementType
                                             : Type::Any();
        loopEnv->define(gm->varName, elemType, false);
        checkStmt(gm->body.get(), loopEnv);
        return;
    }

    if (auto *r = dynamic_cast<const ReturnStmt *>(stmt))
    {
        if (currentFunctionReturnType && !currentFunctionReturnType->isAny())
        {
            std::shared_ptr<Type> valType = r->value ? checkExpr(r->value.get(), env) : Type::Nalla();
            if (!valType->isAssignableTo(*currentFunctionReturnType))
            {
                throw std::runtime_error("Line " + std::to_string(r->line) + ": Dhokha! Jugaad ne '" +
                                         currentFunctionReturnType->toString() + "' wapas karne ka wada kiya tha, par '" +
                                         valType->toString() + "' fenk diya!");
            }
        }
        else if (r->value)
        {
            checkExpr(r->value.get(), env);
        }
        return;
    }

    if (dynamic_cast<const BreakStmt *>(stmt) || dynamic_cast<const ContinueStmt *>(stmt))
    {
        return;
    }

    if (auto *f = dynamic_cast<const FuncDeclStmt *>(stmt))
    {
        std::vector<std::shared_ptr<Type>> paramTypes;
        for (const auto &p : f->paramList)
        {
            paramTypes.push_back(p.typeAnnotation ? p.typeAnnotation : Type::Any());
        }
        auto fnType = Type::Function(
            paramTypes,
            f->returnTypeAnnotation ? f->returnTypeAnnotation : Type::Any(),
            f->minArity(),
            f->maxArity(),
            f->isVariadic()
        );
        fnType->isOverload = f->isOverload;

        if (!f->name.empty())
        {
            if (f->isOverload)
            {
                env->defineOverload(f->name, fnType);
            }
            else
            {
                auto existing = env->lookup(f->name);
                if (existing && !existing->overloads.empty() &&
                    (existing->type->kind == TypeKind::OVERLOAD || existing->type->kind == TypeKind::FUNCTION))
                {
                    env->defineOverload(f->name, fnType);
                }
                else
                {
                    env->define(f->name, fnType, true);
                }
            }
        }

        auto funcEnv = std::make_shared<TypeEnvironment>(env);
        for (const auto &p : f->paramList)
        {
            if (p.isMapDestructure)
            {
                for (const auto &k : p.destructureKeys)
                {
                    funcEnv->define(k.name, Type::Any(), false);
                }
            }
            else
            {
                funcEnv->define(p.name, p.typeAnnotation ? p.typeAnnotation : Type::Any(), false);
            }
            if (p.defaultValue)
            {
                auto defType = checkExpr(p.defaultValue.get(), env);
                if (p.typeAnnotation && !p.typeAnnotation->isAny())
                {
                    if (!defType->isAssignableTo(*p.typeAnnotation))
                    {
                        throw std::runtime_error("Line " + std::to_string(f->line) + ": Doglapan! Parameter '" +
                                                 p.name + "' ka default value type '" + defType->toString() +
                                                 "' expected type '" + p.typeAnnotation->toString() + "' se match nahi karta!");
                    }
                }
            }
        }

        auto prevRet = currentFunctionReturnType;
        currentFunctionReturnType = f->returnTypeAnnotation;
        checkStmt(f->body.get(), funcEnv);
        currentFunctionReturnType = prevRet;
        return;
    }

    if (auto *dr = dynamic_cast<const DropStmt *>(stmt))
    {
        if (dr->expr)
        {
            checkExpr(dr->expr.get(), env);
        }
        return;
    }

    if (auto *c = dynamic_cast<const ClassDeclStmt *>(stmt))
    {
        env->define(c->name, Type::Class(c->name), true);
        auto classEnv = std::make_shared<TypeEnvironment>(env);
        for (const auto &m : c->methods)
        {
            checkStmt(m.get(), classEnv);
        }
        return;
    }

    if (auto *tc = dynamic_cast<const TryCatchStmt *>(stmt))
    {
        try
        {
            checkStmt(tc->tryBlock.get(), env);
        }
        catch (const std::exception &)
        {
            // Allow intentional runtime negative assertions inside panga / try blocks
        }
        auto catchEnv = std::make_shared<TypeEnvironment>(env);
        catchEnv->define(tc->catchVar, Type::Any(), false);
        checkStmt(tc->catchBlock.get(), catchEnv);
        if (tc->finallyBlock)
        {
            checkStmt(tc->finallyBlock.get(), env);
        }
        return;
    }

    if (auto *th = dynamic_cast<const ThrowStmt *>(stmt))
    {
        checkExpr(th->expression.get(), env);
        return;
    }

    if (dynamic_cast<const ImportStmt *>(stmt))
    {
        return;
    }

    if (auto *ed = dynamic_cast<const EnumDeclStmt *>(stmt))
    {
        env->define(ed->name, Type::Enum(ed->name), true);
        return;
    }

    if (dynamic_cast<const PackageDeclStmt *>(stmt))
    {
        return;
    }

    if (auto *es = dynamic_cast<const ExportStmt *>(stmt))
    {
        if (es->decl) checkStmt(es->decl.get(), env);
        return;
    }

    if (auto *ns = dynamic_cast<const NamespaceDeclStmt *>(stmt))
    {
        auto nsEnv = std::make_shared<TypeEnvironment>(env);
        for (const auto &s : ns->body)
        {
            if (s) checkStmt(s.get(), nsEnv);
        }
        return;
    }

    if (auto *js = dynamic_cast<const JaanchStmt *>(stmt))
    {
        if (js->target) checkExpr(js->target.get(), env);
        for (const auto &arm : js->arms)
        {
            if (arm.guard) checkExpr(arm.guard.get(), env);
            if (arm.bodyExpr) checkExpr(arm.bodyExpr.get(), env);
            if (arm.bodyStmt) checkStmt(arm.bodyStmt.get(), env);
        }
        if (js->defaultArm)
        {
            checkStmt(js->defaultArm.get(), env);
        }
        return;
    }
}

std::shared_ptr<Type> TypeChecker::checkExpr(const Expr *expr, std::shared_ptr<TypeEnvironment> env)
{
    if (!expr) return Type::Any();

    if (dynamic_cast<const IntExpr *>(expr))
    {
        return Type::Ank();
    }

    if (dynamic_cast<const ByteExpr *>(expr))
    {
        return Type::Byte();
    }

    if (dynamic_cast<const BytesExpr *>(expr))
    {
        return Type::Bytes();
    }

    if (auto *fl = dynamic_cast<const FloatExpr *>(expr))
    {
        return fl->isFloat32 ? Type::Float32() : Type::Point();
    }

    if (dynamic_cast<const StringExpr *>(expr))
    {
        return Type::Bol();
    }

    if (dynamic_cast<const BoolExpr *>(expr))
    {
        return Type::Sach();
    }

    if (dynamic_cast<const NullExpr *>(expr))
    {
        return Type::Nalla();
    }

    if (auto *ident = dynamic_cast<const IdentifierExpr *>(expr))
    {
        auto sym = env->lookup(ident->name);
        if (sym && sym->type)
        {
            return sym->type;
        }
        return Type::Any();
    }

    if (auto *assign = dynamic_cast<const AssignExpr *>(expr))
    {
        auto valType = checkExpr(assign->value.get(), env);
        if (!env->assign(assign->name, valType, assign->line))
        {
            env->define(assign->name, valType, false);
        }
        return valType;
    }

    if (auto *da = dynamic_cast<const DestructureAssignExpr *>(expr))
    {
        auto valType = checkExpr(da->value.get(), env);
        std::shared_ptr<Type> elemType = Type::Any();
        if (valType->kind == TypeKind::LIST)
        {
            elemType = valType->elementType ? valType->elementType : Type::Any();
        }
        for (const auto &item : da->items)
        {
            if (!env->assign(item.name, elemType, da->line))
            {
                env->define(item.name, elemType, false);
            }
        }
        return valType;
    }

    if (auto *ca = dynamic_cast<const CompoundAssignExpr *>(expr))
    {
        auto targetType = checkExpr(ca->target.get(), env);
        auto valType = checkExpr(ca->value.get(), env);

        std::shared_ptr<TypeSymbol> sym = nullptr;
        if (auto *ident = dynamic_cast<const IdentifierExpr *>(ca->target.get()))
        {
            sym = env->lookup(ident->name);
            if (sym && sym->isConst)
            {
                throw std::runtime_error("Line " + std::to_string(ca->line) +
                                         ": Shanti gadadhari Bheem! Constant / atal variable '" + ident->name +
                                         "' ko modify nahi kar sakte!");
            }
        }
        else if (auto *deref = dynamic_cast<const DerefExpr *>(ca->target.get()))
        {
            auto ptrType = checkExpr(deref->operand.get(), env);
            if (ptrType->isConst)
            {
                throw std::runtime_error("Line " + std::to_string(ca->line) +
                                         ": Shanti gadadhari Bheem! Const / atal pointer ke through memory mutate nahi kar sakte!");
            }
        }

        if (targetType->isAny() || valType->isAny() || targetType->kind == TypeKind::CLASS)
        {
            return targetType->isAny() ? valType : targetType;
        }

        TokenType op = ca->op.type;
        if (op == TokenType::BIT_AND_ASSIGN || op == TokenType::BIT_OR_ASSIGN ||
            op == TokenType::BIT_XOR_ASSIGN || op == TokenType::SHL_ASSIGN ||
            op == TokenType::SHR_ASSIGN || op == TokenType::MOD_ASSIGN)
        {
            if (targetType->isInteger() && valType->isInteger())
            {
                return targetType;
            }
            throw std::runtime_error("Line " + std::to_string(ca->line) +
                                     ": Aukaat ke bahar! Operator '" + ca->op.value +
                                     "' sirf integer types par chal sakta hai, '" +
                                     targetType->toString() + "' aur '" + valType->toString() + "' par nahi!");
        }

        if (op == TokenType::PLUS_ASSIGN)
        {
            if (targetType->kind == TypeKind::BOL)
            {
                return Type::Bol();
            }
            if (targetType->kind == TypeKind::LIST && valType->kind == TypeKind::LIST)
            {
                return targetType;
            }
            if (targetType->kind == TypeKind::BYTES && valType->kind == TypeKind::BYTES)
            {
                return targetType;
            }
        }

        if (targetType->isNumeric() && valType->isNumeric())
        {
            if (targetType->isInteger() && valType->isInteger())
            {
                return targetType;
            }
            auto widened = (Type::numericRank(targetType->kind) >= Type::numericRank(valType->kind))
                               ? targetType
                               : valType;
            if (sym && sym->isExplicit && !widened->isAssignableTo(*targetType))
            {
                throw std::runtime_error("Line " + std::to_string(ca->line) +
                                         ": Aukaat ke bahar! '" + targetType->toString() +
                                         "' mein '" + widened->toString() + "' assign nahi kar sakte!");
            }
            if (sym && !sym->isExplicit)
            {
                if (auto *ident = dynamic_cast<const IdentifierExpr *>(ca->target.get()))
                {
                    env->assign(ident->name, widened, ca->line);
                }
                return widened;
            }
            return targetType;
        }

        throw std::runtime_error("Line " + std::to_string(ca->line) +
                                 ": Aukaat ke bahar! Operator '" + ca->op.value + "' type '" +
                                 targetType->toString() + "' aur '" + valType->toString() + "' par nahi chal sakta!");
    }

    if (auto *un = dynamic_cast<const UnaryExpr *>(expr))
    {
        auto operandType = checkExpr(un->operand.get(), env);
        if (un->op.type == TokenType::NOT)
        {
            if (operandType->kind == TypeKind::CLASS)
            {
                return Type::Any();
            }
            return Type::Sach();
        }
        if (un->op.type == TokenType::BIT_NOT)
        {
            if (operandType->isInteger())
            {
                return operandType;
            }
            if (operandType->isAny() || operandType->kind == TypeKind::CLASS)
            {
                return Type::Any();
            }
            throw std::runtime_error("Line " + std::to_string(un->line) + ": Aukaat ke bahar! Unary operator '~' sirf integer types par chal sakta hai, mila '" +
                                     operandType->toString() + "'!");
        }
        if (un->op.type == TokenType::MINUS || un->op.type == TokenType::PLUS)
        {
            if (operandType->isNumeric())
            {
                return operandType;
            }
            if (operandType->isAny() || operandType->kind == TypeKind::CLASS)
            {
                return Type::Any();
            }
            throw std::runtime_error("Line " + std::to_string(un->line) + ": Aukaat ke bahar! Unary operator '" +
                                     un->op.value + "' type '" + operandType->toString() + "' par nahi chal sakta!");
        }
        return Type::Any();
    }

    if (auto *b = dynamic_cast<const BinaryExpr *>(expr))
    {
        auto left = checkExpr(b->left.get(), env);
        auto right = checkExpr(b->right.get(), env);

        // Escape hatch for dynamic types
        if (left->isAny() || right->isAny())
        {
            return Type::Any();
        }

        // Allow Tantrik methods on classes
        if (left->kind == TypeKind::CLASS)
        {
            return Type::Any();
        }

        auto widenNumeric = [](const std::shared_ptr<Type> &a, const std::shared_ptr<Type> &bType) -> std::shared_ptr<Type> {
            return (Type::numericRank(a->kind) >= Type::numericRank(bType->kind)) ? a : bType;
        };

        TokenType op = b->op.type;

        // Equality operators
        if (op == TokenType::EQUAL || op == TokenType::NOT_EQUAL)
        {
            return Type::Sach();
        }

        // Logical operators
        if (op == TokenType::AUR || op == TokenType::YA)
        {
            return Type::Sach();
        }

        // Plus operator
        if (op == TokenType::PLUS)
        {
            if (left->kind == TypeKind::BOL || right->kind == TypeKind::BOL)
            {
                return Type::Bol();
            }
            if (left->isNumeric() && right->isNumeric())
            {
                return widenNumeric(left, right);
            }
            if (left->kind == TypeKind::LIST && right->kind == TypeKind::LIST)
            {
                return left;
            }
            if (left->kind == TypeKind::BYTES && right->kind == TypeKind::BYTES)
            {
                return Type::Bytes();
            }
            if (left->kind == TypeKind::TUPLE && right->kind == TypeKind::TUPLE)
            {
                return Type::Tuple();
            }
            if (left->kind == TypeKind::SET && right->kind == TypeKind::SET)
            {
                return left;
            }
            throw std::runtime_error("Line " + std::to_string(b->line) + ": Aukaat ke bahar! Operator '+' type '" +
                                     left->toString() + "' aur '" + right->toString() + "' ke beech nahi chal sakta!");
        }

        // Multiply operator
        if (op == TokenType::MULTIPLY)
        {
            if ((left->kind == TypeKind::BOL && right->isInteger()) ||
                (left->isInteger() && right->kind == TypeKind::BOL))
            {
                return Type::Bol();
            }
            if ((left->kind == TypeKind::BYTES && right->isInteger()) ||
                (left->isInteger() && right->kind == TypeKind::BYTES))
            {
                return Type::Bytes();
            }
            if ((left->kind == TypeKind::LIST && right->isInteger()) ||
                (left->isInteger() && right->kind == TypeKind::LIST))
            {
                return (left->kind == TypeKind::LIST) ? left : right;
            }
            if (left->isNumeric() && right->isNumeric())
            {
                return widenNumeric(left, right);
            }
            throw std::runtime_error("Line " + std::to_string(b->line) + ": Aukaat ke bahar! Operator '*' type '" +
                                     left->toString() + "' aur '" + right->toString() + "' ke beech nahi chal sakta!");
        }

        // Minus, Divide, Modulo
        if (op == TokenType::MINUS || op == TokenType::DIVIDE || op == TokenType::MOD)
        {
            if (op == TokenType::MINUS && left->kind == TypeKind::SET && right->kind == TypeKind::SET)
            {
                return left;
            }
            if (op == TokenType::MOD)
            {
                if (left->isInteger() && right->isInteger())
                {
                    return widenNumeric(left, right);
                }
                throw std::runtime_error("Line " + std::to_string(b->line) + ": Aukaat ke bahar! Operator '%' sirf integer types par chal sakta hai, '" +
                                         left->toString() + "' aur '" + right->toString() + "' par nahi!");
            }
            if (left->isNumeric() && right->isNumeric())
            {
                return widenNumeric(left, right);
            }
            throw std::runtime_error("Line " + std::to_string(b->line) + ": Aukaat ke bahar! Operator '" +
                                     b->op.value + "' type '" + left->toString() + "' aur '" +
                                     right->toString() + "' ke beech nahi chal sakta!");
        }

        // Bitwise operators: &, |, ^, <<, >>
        if (op == TokenType::BIT_AND || op == TokenType::BIT_OR || op == TokenType::BIT_XOR ||
            op == TokenType::SHL || op == TokenType::SHR)
        {
            if (left->isInteger() && right->isInteger())
            {
                return widenNumeric(left, right);
            }
            throw std::runtime_error("Line " + std::to_string(b->line) + ": Aukaat ke bahar! Bitwise operator '" +
                                     b->op.value + "' sirf integer types par chal sakta hai, '" +
                                     left->toString() + "' aur '" + right->toString() + "' par nahi!");
        }

        // Comparison operators: <, <=, >, >=
        if (op == TokenType::LESS_THAN || op == TokenType::LESS_THAN_EQUAL ||
            op == TokenType::GREATER_THAN || op == TokenType::GREATER_THAN_EQUAL)
        {
            if ((left->isNumeric() && right->isNumeric()) ||
                (left->kind == TypeKind::BOL && right->kind == TypeKind::BOL))
            {
                return Type::Sach();
            }
            throw std::runtime_error("Line " + std::to_string(b->line) + ": Seb ko santre se mat tolo! '" +
                                     left->toString() + "' aur '" + right->toString() + "' ko compare nahi kar sakte!");
        }

        return Type::Any();
    }

    if (auto *call = dynamic_cast<const CallExpr *>(expr))
    {
        auto calleeType = checkExpr(call->callee.get(), env);
        std::vector<std::shared_ptr<Type>> argTypes;
        for (const auto &arg : call->args)
        {
            argTypes.push_back(checkExpr(arg.get(), env));
        }

        std::string funcName = "jugaad";
        if (auto *ident = dynamic_cast<const IdentifierExpr *>(call->callee.get()))
        {
            funcName = ident->name;
        }

        if (calleeType->kind == TypeKind::OVERLOAD)
        {
            return resolveOverload(calleeType->overloads, argTypes, funcName, call->line);
        }

        if (calleeType->kind == TypeKind::FUNCTION)
        {
            if (calleeType->isOverload)
            {
                return resolveOverload({calleeType}, argTypes, funcName, call->line);
            }

            size_t paramCount = calleeType->paramTypes.size();
            for (size_t i = 0; i < paramCount && i < argTypes.size(); ++i)
            {
                auto expectedParamType = calleeType->paramTypes[i];
                auto actualArgType = argTypes[i];
                if (expectedParamType && !expectedParamType->isAny())
                {
                    if (!actualArgType->isAssignableTo(*expectedParamType))
                    {
                        throw std::runtime_error("Line " + std::to_string(call->line) +
                                                 ": Doglapan! Jugaad parameter ko '" +
                                                 expectedParamType->toString() +
                                                 "' chahiye tha, par tumne '" +
                                                 actualArgType->toString() + "' pass kiya!");
                    }
                }
            }
            return calleeType->returnType ? calleeType->returnType : Type::Any();
        }

        if (calleeType->kind == TypeKind::CLASS || calleeType->kind == TypeKind::GENERIC_INSTANCE)
        {
            return calleeType;
        }

        return Type::Any();
    }

    if (dynamic_cast<const PoochExpr *>(expr))
    {
        return Type::Bol();
    }

    if (dynamic_cast<const GetExpr *>(expr))
    {
        return Type::Any();
    }

    if (auto *set = dynamic_cast<const SetExpr *>(expr))
    {
        auto objType = checkExpr(set->object.get(), env);
        auto valType = checkExpr(set->value.get(), env);
        if (objType && objType->kind == TypeKind::GENERIC_INSTANCE && !objType->typeArgs.empty())
        {
            auto expectedType = objType->typeArgs[0];
            if (!valType->isAssignableTo(*expectedType))
            {
                std::string msg = "Line " + std::to_string(set->line) +
                                  ": Doglapan! Field '" + set->name + "' par '" + expectedType->toString() +
                                  "' expect kiya tha par mila '" + valType->toString() + "'!";
                throw std::runtime_error(msg);
            }
        }
        return valType;
    }

    if (auto *arr = dynamic_cast<const ArrayLiteralExpr *>(expr))
    {
        if (arr->elements.empty())
        {
            return Type::List(Type::Any());
        }
        std::shared_ptr<Type> commonType = checkExpr(arr->elements[0].get(), env);
        for (size_t i = 1; i < arr->elements.size(); ++i)
        {
            auto t = checkExpr(arr->elements[i].get(), env);
            if (!t->isAssignableTo(*commonType))
            {
                if (commonType->isAssignableTo(*t))
                {
                    commonType = t;
                }
                else
                {
                    commonType = Type::Any();
                    break;
                }
            }
        }
        return Type::List(commonType);
    }

    if (auto *tup = dynamic_cast<const TupleExpr *>(expr))
    {
        std::vector<std::shared_ptr<Type>> elemTypes;
        for (const auto &el : tup->elements)
        {
            elemTypes.push_back(checkExpr(el.get(), env));
        }
        return Type::Tuple(std::move(elemTypes));
    }

    if (auto *st = dynamic_cast<const SetLiteralExpr *>(expr))
    {
        if (st->elements.empty())
        {
            return Type::Set(Type::Any());
        }
        std::shared_ptr<Type> commonType = checkExpr(st->elements[0].get(), env);
        for (size_t i = 1; i < st->elements.size(); ++i)
        {
            auto t = checkExpr(st->elements[i].get(), env);
            if (!t->isAssignableTo(*commonType))
            {
                if (commonType->isAssignableTo(*t))
                {
                    commonType = t;
                }
                else
                {
                    commonType = Type::Any();
                    break;
                }
            }
        }
        return Type::Set(commonType);
    }

    if (auto *t = dynamic_cast<const TernaryExpr *>(expr))
    {
        if (t->condition) checkExpr(t->condition.get(), env);
        auto thenType = t->thenBranch ? checkExpr(t->thenBranch.get(), env) : Type::Any();
        auto elseType = t->elseBranch ? checkExpr(t->elseBranch.get(), env) : Type::Any();
        if (thenType == elseType) return thenType;
        return Type::Any();
    }

    if (auto *sp = dynamic_cast<const SpreadExpr *>(expr))
    {
        return sp->expr ? checkExpr(sp->expr.get(), env) : Type::Any();
    }

    if (auto *map = dynamic_cast<const MapLiteralExpr *>(expr))
    {
        if (map->entries.empty())
        {
            return Type::Map(Type::Any(), Type::Any());
        }
        for (const auto &entry : map->entries)
        {
            if (entry.first) checkExpr(entry.first.get(), env);
            if (entry.second) checkExpr(entry.second.get(), env);
        }
        return Type::Map(Type::Any(), Type::Any());
    }

    if (auto *jsx = dynamic_cast<const JsxElementExpr *>(expr))
    {
        for (const auto &[key, val] : jsx->props)
        {
            if (val) checkExpr(val.get(), env);
        }
        for (const auto &child : jsx->children)
        {
            if (child) checkExpr(child.get(), env);
        }
        return Type::Any();
    }

    if (auto *idx = dynamic_cast<const IndexExpr *>(expr))
    {
        auto objType = checkExpr(idx->target.get(), env);
        if (objType->kind == TypeKind::CLASS)
        {
            auto *targetId = dynamic_cast<const IdentifierExpr *>(idx->target.get());
            if (targetId && targetId->name == objType->name)
            {
                std::vector<std::shared_ptr<Type>> typeArgs;
                if (!idx->indices.empty())
                {
                    for (const auto &item : idx->indices)
                    {
                        if (auto *idExpr = dynamic_cast<const IdentifierExpr *>(item.get()))
                        {
                            typeArgs.push_back(Type::fromTypeName(idExpr->name));
                        }
                    }
                }
                else if (auto *idExpr = dynamic_cast<const IdentifierExpr *>(idx->index.get()))
                {
                    if (idExpr->name == "ank" || idExpr->name == "int" || idExpr->name == "point" ||
                        idExpr->name == "float" || idExpr->name == "bol" || idExpr->name == "str" ||
                        idExpr->name == "sach" || idExpr->name == "bool" || idExpr->name == "any" ||
                        env->lookup(idExpr->name) != nullptr)
                    {
                        typeArgs.push_back(Type::fromTypeName(idExpr->name));
                    }
                }
                if (!typeArgs.empty())
                {
                    return Type::GenericInstance(objType->name, std::move(typeArgs));
                }
            }
        }
        if (idx->index) checkExpr(idx->index.get(), env);
        if (objType->kind == TypeKind::LIST && objType->elementType)
        {
            return objType->elementType;
        }
        if (objType->kind == TypeKind::MAP && objType->valueType)
        {
            return objType->valueType;
        }
        if (objType->kind == TypeKind::BOL)
        {
            return Type::Bol();
        }
        if (objType->kind == TypeKind::BYTES)
        {
            return Type::Byte();
        }
        return Type::Any();
    }

    if (auto *idxAssign = dynamic_cast<const IndexAssignExpr *>(expr))
    {
        checkExpr(idxAssign->target.get(), env);
        checkExpr(idxAssign->index.get(), env);
        return checkExpr(idxAssign->value.get(), env);
    }

    if (auto *lam = dynamic_cast<const LambdaExpr *>(expr))
    {
        if (lam->declaration)
        {
            std::vector<std::shared_ptr<Type>> pTypes;
            for (const auto &p : lam->declaration->paramList)
            {
                pTypes.push_back(p.typeAnnotation ? p.typeAnnotation : Type::Any());
            }
            auto fnType = Type::Function(pTypes, lam->declaration->returnTypeAnnotation ? lam->declaration->returnTypeAnnotation : Type::Any());

            auto lamEnv = std::make_shared<TypeEnvironment>(env);
            for (const auto &p : lam->declaration->paramList)
            {
                if (p.isMapDestructure)
                {
                    for (const auto &k : p.destructureKeys)
                    {
                        lamEnv->define(k.name, Type::Any(), false);
                    }
                }
                else
                {
                    lamEnv->define(p.name, p.typeAnnotation ? p.typeAnnotation : Type::Any(), p.typeAnnotation != nullptr);
                }
            }

            auto prevRet = currentFunctionReturnType;
            currentFunctionReturnType = lam->declaration->returnTypeAnnotation;
            checkStmt(lam->declaration->body.get(), lamEnv);
            currentFunctionReturnType = prevRet;

            return fnType;
        }
        return Type::Function({}, Type::Any());
    }

    if (auto *sp = dynamic_cast<const SpreadExpr *>(expr))
    {
        return checkExpr(sp->expr.get(), env);
    }

    if (auto *b = dynamic_cast<const BorrowExpr *>(expr))
    {
        return checkExpr(b->operand.get(), env);
    }

    if (auto *fs = dynamic_cast<const FStringExpr *>(expr))
    {
        for (const auto &p : fs->parts)
        {
            checkExpr(p.get(), env);
        }
        return Type::Bol();
    }

    if (auto *aw = dynamic_cast<const AwaitExpr *>(expr))
    {
        return checkExpr(aw->expression.get(), env);
    }

    if (auto *addrOf = dynamic_cast<const AddressOfExpr *>(expr))
    {
        if (!addrOf->operand)
        {
            throw std::runtime_error("Line " + std::to_string(addrOf->line) +
                ": Doglapan! AddressOf ka operand gayab hai!");
        }

        if (!isLValue(addrOf->operand.get()))
        {
            throw std::runtime_error("Line " + std::to_string(addrOf->line) +
                ": Doglapan! Sirf variable ya memory location ka patta liya ja sakta hai, temporary rvalue ka nahi!");
        }

        auto operandType = checkExpr(addrOf->operand.get(), env);

        bool isMut = true;
        bool isConstTarget = false;
        if (auto *ident = dynamic_cast<const IdentifierExpr *>(addrOf->operand.get()))
        {
            auto sym = env->lookup(ident->name);
            if (sym && sym->isConst)
            {
                isMut = false;
                isConstTarget = true;
            }
        }

        auto res = Type::Pointer(operandType, isMut);
        res->isConst = isConstTarget;
        return res;
    }

    if (auto *deref = dynamic_cast<const DerefExpr *>(expr))
    {
        if (!deref->operand)
        {
            throw std::runtime_error("Line " + std::to_string(deref->line) +
                ": Aukaat ke bahar! Dereference ka operand gayab hai!");
        }

        auto ptrType = checkExpr(deref->operand.get(), env);

        if (ptrType->isAny() || ptrType->kind == TypeKind::NALLA)
        {
            return Type::Any();
        }

        if (ptrType->kind != TypeKind::POINTER)
        {
            throw std::runtime_error("Line " + std::to_string(deref->line) +
                ": Aukaat ke bahar! Dereference '*' sirf pointer type par chal sakta hai, mila '" +
                ptrType->toString() + "'!");
        }

        return ptrType->elementType ? ptrType->elementType : Type::Any();
    }

    if (auto *derefAssign = dynamic_cast<const DerefAssignExpr *>(expr))
    {
        if (!derefAssign->pointer || !derefAssign->value)
        {
            throw std::runtime_error("Line " + std::to_string(derefAssign->line) +
                ": Aukaat ke bahar! Deref assignment incomplete hai!");
        }

        auto ptrType = checkExpr(derefAssign->pointer.get(), env);
        auto valType = checkExpr(derefAssign->value.get(), env);

        if (ptrType->isAny() || ptrType->kind == TypeKind::NALLA)
        {
            return valType;
        }

        if (ptrType->kind != TypeKind::POINTER)
        {
            throw std::runtime_error("Line " + std::to_string(derefAssign->line) +
                ": Aukaat ke bahar! Dereference assignment sirf pointer par chal sakta hai, mila '" +
                ptrType->toString() + "'!");
        }

        if (ptrType->isConst)
        {
            throw std::runtime_error("Line " + std::to_string(derefAssign->line) +
                ": Shanti gadadhari Bheem! Const / atal pointer ke through memory mutate nahi kar sakte!");
        }

        if (ptrType->elementType && !ptrType->elementType->isAny())
        {
            if (!valType->isAssignableTo(*ptrType->elementType))
            {
                throw std::runtime_error("Line " + std::to_string(derefAssign->line) +
                    ": Aukaat ke bahar! Pointer type '" + ptrType->toString() +
                    "' mein '" + valType->toString() + "' assign nahi kar sakte!");
            }
        }

        return valType;
    }

    if (auto *mv = dynamic_cast<const MoveExpr *>(expr))
    {
        return mv->operand ? checkExpr(mv->operand.get(), env) : Type::Any();
    }

    if (dynamic_cast<const ScopedAccessExpr *>(expr))
    {
        return Type::Any();
    }

    if (auto *ss = dynamic_cast<const ScopedSetExpr *>(expr))
    {
        return ss->value ? checkExpr(ss->value.get(), env) : Type::Any();
    }

    if (auto *tp = dynamic_cast<const TryPropagateExpr *>(expr))
    {
        if (tp->expression)
        {
            auto innerType = checkExpr(tp->expression.get(), env);
            if (innerType && (innerType->kind == TypeKind::OPTION || innerType->kind == TypeKind::RESULT))
            {
                return innerType->elementType ? innerType->elementType : Type::Any();
            }
            return innerType;
        }
        return Type::Any();
    }

    if (auto *je = dynamic_cast<const JaanchExpr *>(expr))
    {
        if (je->target) checkExpr(je->target.get(), env);
        for (const auto &arm : je->arms)
        {
            if (arm.guard) checkExpr(arm.guard.get(), env);
            if (arm.bodyExpr) checkExpr(arm.bodyExpr.get(), env);
            if (arm.bodyStmt) checkStmt(arm.bodyStmt.get(), env);
        }
        if (je->defaultBodyExpr) checkExpr(je->defaultBodyExpr.get(), env);
        if (je->defaultBodyStmt) checkStmt(je->defaultBodyStmt.get(), env);
        return Type::Any();
    }

    return Type::Any();
}

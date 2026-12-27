#pragma once
#include <string>
#include <vector>
 
namespace geo {
 
/// Abstract base for anything with an area.
class Shape {
public:
  virtual ~Shape() = default;
  /// Computes the area in square units.
  virtual double area() const = 0;
  /// Human-readable name of the shape.
  virtual std::string name() const = 0;
};
 
/// A circle defined by its radius.
class Circle : public Shape {
public:
  /// Constructs a circle of radius \p r.
  explicit Circle(double r);
  double area() const override;
  std::string name() const override;
 
private:
  double radius_;
};
 
/// An axis-aligned rectangle.
class Rect : public Shape {
public:
  Rect(double w, double h);
  double area() const override;
  std::string name() const override;
 
private:
  double w_, h_;
};
 
/// Sums the area of every shape.
/// \param shapes Non-owning pointers; must not be null.
/// \return The total area.
double totalArea(const std::vector<const Shape *> &shapes);
 
} // namespace geo